"""One sandbox, process, report and fresh source tree per observation."""

from __future__ import annotations

import json
import secrets
import sys
import tempfile
from pathlib import Path

from . import sandbox
from .compare_sources import fingerprint, materialize
from .tools.builtin import scrubbed_env
from .verify import CHECK_OUTPUT_LIMIT_BYTES, _run_bounded, _sandbox_apply_fails

ATTEMPT_TIMEOUT = 30

# Bubblewrap reports both SIGTERM and a normal exit 143 as 143. Observe the
# direct child inside the existing sandbox before the launcher folds its status.
_WAIT = r"""
import subprocess, sys
try:
    status = subprocess.call(sys.argv[2:])
except OSError:
    print("\nHARNESSIE_WAIT", sys.argv[1], "launch_failed", file=sys.stderr, flush=True)
    sys.exit(2)
print("\nHARNESSIE_WAIT", sys.argv[1], status, file=sys.stderr, flush=True)
sys.exit(status if status >= 0 else 128 - status)
"""


def _child_status(stderr, token, outer):
    frames = [line for line in stderr.splitlines() if line.startswith("HARNESSIE_WAIT ")]
    if len(frames) != 1:
        return None
    fields = frames[0].split()
    if len(fields) != 3 or fields[1] != token:
        return None
    if fields[2] == "launch_failed" and outer == 2:
        return "launch_failed"
    try:
        status = int(fields[2])
    except ValueError:
        return None
    if not -127 <= status <= 255 or outer != (status if status >= 0 else 128 - status):
        return None
    return status


def _runner_problem(result, code, node, challenge, root):
    """Cross-check private evidence. Return only fixed reason IDs to the portable result."""
    if result["challenge"] != challenge or result["node"] != node:
        return "invalid_report"
    if type(result["exit"]) is not int or result["exit"] != code:
        return "exit_mismatch"
    errors = result["errors"]
    if not isinstance(errors, list) or not all(isinstance(x, str) for x in errors):
        return "invalid_report"
    if "pytest_unavailable" in errors:
        return "pytest_unavailable"
    if not all(isinstance(result[x], str) and result[x] for x in ("python", "pytest")):
        return "invalid_report"
    if "custom_exit" in errors:
        return "custom_exit"
    initial = result["session_exit"]
    if initial is not None and type(initial) is not int:
        return "invalid_report"
    if (
        code == 6
        and initial == 0
        and "warning_policy_changed" in errors
        and (
            type(result["limit"]) is int
            and type(result["warnings"]) is int
            and result["warnings"] > result["limit"]
        )
    ):
        return "warning_limit"
    if initial is not None and initial != code:
        return "exit_mismatch" if code in (0, 1) else "custom_exit"
    if code == 3 or "runner_error" in errors:
        return "runner_error"
    if "collection_error" in errors:
        return "collection_error"
    if code == 2:
        return "interrupted"
    if code == 4:
        return "usage_error"
    if node in result["deselected"]:
        return "deselected"
    if code == 5:
        return "no_tests"
    if code not in (0, 1):
        return "custom_exit"
    if initial is None:
        return "invalid_report"
    for problem in (
        "unexpected_plugin",
        "execution_override",
        "trace_unavailable",
        "discovery_override",
        "report_conflict",
        "warning_policy_changed",
    ):
        if problem in errors:
            return problem
    if errors or result["collected"] != [node]:
        return "invalid_report"
    return _execution_problem(result, code, node, root)


def _execution_problem(result, code, node, root):
    # A single matching node ID is insufficient if a hook has rewritten the run.
    plugins = result["plugins"]
    if (
        not isinstance(plugins, list)
        or not plugins
        or not all(
            isinstance(pair, list)
            and len(pair) == 2
            and all(isinstance(x, str) and x for x in pair)
            for pair in plugins
        )
    ):
        return "invalid_report"
    expected = {
        "root": str(root),
        "ini": str(root.parent / "pytest.ini"),
        "args": [node],
        "importmode": "importlib",
        "collect_only": False,
        "keyword": "",
        "mark": "",
    }
    if result["configuration"] != [expected, expected]:
        return "discovery_override"
    phases = result["phases"]
    if result["logged"] != [[p["node"], p["when"], p["outcome"]] for p in phases]:
        return "report_conflict"
    if (code == 1) != any(p["outcome"] == "failed" for p in phases):
        return "exit_mismatch"
    if any(
        p["node"] != node or type(p["expected"]) is not bool or type(p["xpass"]) is not bool
        for p in phases
    ):
        return "invalid_report"
    return None


def interpret(result, code, node, expected, challenge, root):
    invalid = {
        "outcome": "unknown",
        "phase": "runner",
        "import_in_snapshot": None,
        "assertion": None,
        "reason": "invalid_report",
    }
    problem = _runner_problem(result, code, node, challenge, root)
    if problem:
        phase = (
            "collection"
            if problem in ("collection_error", "no_tests", "deselected", "discovery_override")
            else "runner"
        )
        return dict(invalid, phase=phase, reason=problem)
    phases = result["phases"]
    for p in phases:
        if p["when"] not in ("setup", "call", "teardown"):
            return invalid
        if p["expected"] or p["xpass"]:
            reason = "unexpected_pass" if p["xpass"] else "expected_failure"
            return dict(invalid, phase=p["when"], reason=reason)
        if p["outcome"] == "skipped":
            return dict(invalid, phase=p["when"], reason="skipped")
        if p["when"] in ("setup", "teardown") and p["outcome"] != "passed":
            return dict(invalid, phase=p["when"], reason=p["when"] + "_error")
    if [p["when"] for p in phases] != ["setup", "call", "teardown"]:
        return invalid
    call = phases[1]
    if not isinstance(result["live"], dict) or not isinstance(call["live"], dict):
        return invalid
    if result["live"] or call["live"]:
        return dict(invalid, phase="call", reason="wrong_import", import_in_snapshot=False)
    if not all(expected == origins for origins in (call["origins"], result["final"])):
        known = all(v for origins in (call["origins"], result["final"]) for v in origins.values())
        return dict(
            invalid,
            phase="call",
            reason="wrong_import" if known else "unknown_import",
            import_in_snapshot=False if known else None,
        )
    sites = result.get("assertions")
    if not isinstance(sites, list) or not all(type(line) is int and line > 0 for line in sites):
        return invalid
    if code == 0 and call["outcome"] == "passed" and "assertion" not in call:
        return {
            "outcome": "passed",
            "phase": "call",
            "assertion": None,
            "reason": "passed",
            "import_in_snapshot": True,
        }
    assertion = call.get("assertion")
    if code == 1 and call["outcome"] == "failed" and assertion is not None:
        if not (
            isinstance(assertion, list)
            and len(assertion) == 2
            and type(assertion[0]) is int
            and assertion[0] >= 0
            and isinstance(assertion[1], str)
        ):
            return invalid
        # pytest's traceback line is zero-based. Python trace lines are one-based.
        if assertion[0] + 1 not in sites:
            return dict(
                invalid, phase="call", reason="unverified_assertion", import_in_snapshot=True
            )
        return {
            "outcome": "assertion",
            "phase": "call",
            "assertion": fingerprint(call["assertion"]),
            "reason": "assertion",
            "import_in_snapshot": True,
        }
    return dict(invalid, phase="call", reason="nonqualifying_call", import_in_snapshot=True)


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate report field")
    return fields


def _unavailable(reason):
    return {
        "outcome": "unknown",
        "phase": "runner",
        "native_exit": None,
        "signal": None,
        "assertion": None,
        "import_in_snapshot": None,
        "reason": reason,
    }


def attempt(python, files, node, modules, checkout, proof):
    temporary = None
    try:
        backend = sandbox.backend_name()
        if backend not in ("seatbelt", "bwrap"):
            return _unavailable("sandbox_unavailable")
        temporary = tempfile.TemporaryDirectory(prefix="harnessie-compare-")
        workspace = Path(temporary.name).resolve()
        proof["temporary"] = str(workspace)
        return _execute(python, files, node, modules, checkout, proof, backend, workspace)
    except KeyboardInterrupt:
        # The bounded launcher tears down the process group in its finally block.
        return _unavailable("cancelled")
    except sandbox.SandboxUnavailable as exc:
        proof["error"] = str(exc)
        return _unavailable("sandbox_unavailable")
    except OSError as exc:
        proof["error"] = str(exc)
        return _unavailable("launch_failed")
    finally:
        # Removal is a delivery-independent operation. Keep the completed observation
        # even if the OS refuses cleanup, and stop before the next process starts.
        if temporary is not None:
            try:
                temporary.cleanup()
            except (OSError, KeyboardInterrupt) as exc:
                proof["cleanup_error"] = repr(exc)
                if isinstance(exc, KeyboardInterrupt):
                    proof["cleanup_cancelled"] = True


def _execute(python, files, node, modules, checkout, proof, backend, workspace):
    obs = _unavailable("launch_failed")
    root, scratch = workspace / "project", workspace / "scratch"
    root.mkdir()
    scratch.mkdir()
    materialize(root, files)
    (workspace / "pytest.ini").write_text("[pytest]\n")
    expected = {k: str(root / p) for k, p in modules.items()}
    token = secrets.token_hex(24)
    program = Path(__file__).with_name("_pytest_observer.py").read_text()
    argv = [
        str(python),
        "-I",
        "-B",
        "-c",
        program,
        node,
        json.dumps(sorted(modules)),
        token,
        checkout,
    ]
    proof.update(workspace=str(root), command=argv, backend=backend, expected=expected)
    # Build protection for the real home before assigning an isolated child home.
    if backend == "seatbelt":
        launch = sandbox.wrap(argv, workspace, allow_network=False)
        # The regular profile allows /tmp writes. Protect even projects under /tmp.
        launch[2] += (
            '\n(deny file-write* (subpath "/"))\n(allow file-write-data (literal "/dev/null"))\n'
            f"(allow file-write* (subpath {json.dumps(str(scratch))}))"
        )
    else:
        supervisor = [sys.executable, "-I", "-S", "-B", "-c", _WAIT, token, *argv]
        launch = sandbox.wrap(supervisor, workspace, allow_network=False, readonly_paths=(root,))
        if launch[0] != "bwrap":
            return dict(obs, reason="sandbox_unavailable")
        # Terminating the namespace reaper also terminates the supervised child.
        launch.insert(1, "--unshare-pid")
    env = dict(scrubbed_env(), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    for name in ("HOME", "TMPDIR", "XDG_CACHE_HOME"):
        (scratch / name).mkdir()
        env[name] = str(scratch / name)
    env["TEMP"] = env["TMP"] = env["TMPDIR"]
    proc = _run_bounded(
        launch, cwd=root, env=env, timeout=ATTEMPT_TIMEOUT, limit=CHECK_OUTPUT_LIMIT_BYTES
    )
    code = proc.returncode
    if code is not None and code < 0:
        obs["signal"] = -code
    else:
        obs["native_exit"] = code
    proof.update(
        timed_out=proc.timed_out,
        escaped=proc.escaped,
        stdout_over=proc.stdout_over,
        stderr_over=proc.stderr_over,
        stdout=proc.stdout.decode(errors="replace"),
        stderr=proc.stderr.decode(errors="replace"),
    )
    if proc.escaped or proc.timed_out or proc.truncated:
        reason = "escaped" if proc.escaped else "timeout" if proc.timed_out else "truncated"
        return dict(obs, reason=reason)
    if backend == "bwrap" and obs["signal"] is None:
        proof["launcher_exit"] = code
        status = _child_status(proof["stderr"], token, code)
        if status == "launch_failed":
            return _unavailable("launch_failed")
        if status is None:
            return dict(obs, reason="exit_mismatch")
        if status < 0:
            obs.update(native_exit=None, signal=-status)
    if obs["signal"] is not None:
        return dict(obs, reason="signal")
    if (
        code == 71
        and backend == "seatbelt"
        and "sandbox_apply" in proof["stderr"]
        and _sandbox_apply_fails(launch, argv, root, env)
    ):
        return dict(obs, reason="sandbox_unavailable")
    frames = [x for x in proof["stdout"].splitlines() if x.startswith("HARNESSIE_RESULT ")]
    if len(frames) != 1:
        return dict(obs, reason="duplicate_report" if frames else "missing_report")
    try:
        report = json.loads(
            frames[0].removeprefix("HARNESSIE_RESULT "), object_pairs_hook=_unique_fields
        )
        proof["report"] = report
        obs.update(interpret(report, code, node, expected, token, root))
        if obs["outcome"] != "unknown":
            proof["environment"] = (report["python"], report["pytest"])
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError):
        return dict(obs, reason="invalid_report")
    return obs
