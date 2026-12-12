"""One sandbox, process, report and fresh source tree per observation."""

from __future__ import annotations

import json
import secrets
import tempfile
from pathlib import Path

from . import sandbox
from .compare_sources import fingerprint, materialize
from .tools.builtin import scrubbed_env
from .verify import CHECK_OUTPUT_LIMIT_BYTES, _run_bounded


def interpret(result, code, node, expected, challenge):
    invalid = {
        "outcome": "unknown",
        "phase": "runner",
        "import_in_snapshot": None,
        "assertion": None,
        "reason": "invalid_report",
    }
    if (
        result["challenge"] != challenge
        or result["node"] != node
        or result["exit"] != code
        or code not in (0, 1)
        or result["errors"]
        or result["collected"] != [node]
    ):
        if "collection" in result["errors"]:
            invalid.update(phase="collection", reason="collection_error")
        return invalid
    phases = result["phases"]
    if any(p["node"] != node or p["expected"] for p in phases):
        return invalid
    for p in phases:
        if p["when"] in ("setup", "teardown") and p["outcome"] != "passed":
            return dict(invalid, phase=p["when"], reason=p["when"] + "_error")
    if [p["when"] for p in phases] != ["setup", "call", "teardown"]:
        return invalid
    call = phases[1]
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
    if code == 0 and call["outcome"] == "passed" and not call.get("assertion"):
        return {
            "outcome": "passed",
            "phase": "call",
            "assertion": None,
            "reason": "passed",
            "import_in_snapshot": True,
        }
    if code == 1 and call["outcome"] == "failed" and call.get("assertion"):
        return {
            "outcome": "assertion",
            "phase": "call",
            "assertion": fingerprint(call["assertion"]),
            "reason": "assertion",
            "import_in_snapshot": True,
        }
    return dict(invalid, phase="call", reason="nonqualifying_call", import_in_snapshot=True)


def attempt(python, files, node, modules, checkout, proof):
    obs = {
        "outcome": "unknown",
        "phase": "runner",
        "native_exit": None,
        "signal": None,
        "assertion": None,
        "import_in_snapshot": None,
        "reason": "launch_failed",
    }
    backend = sandbox.backend_name()
    if backend not in ("seatbelt", "bwrap"):
        return dict(obs, reason="sandbox_unavailable")
    with tempfile.TemporaryDirectory(prefix="harnessie-") as tmp:
        workspace = Path(tmp).resolve()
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
            launch = sandbox.wrap(argv, workspace, allow_network=False, readonly_paths=(root,))
            if launch[0] != "bwrap":
                return dict(obs, reason="sandbox_unavailable")
        env = dict(scrubbed_env(), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
        for name in ("HOME", "TMPDIR", "XDG_CACHE_HOME"):
            (scratch / name).mkdir()
            env[name] = str(scratch / name)
        env["TEMP"] = env["TMP"] = env["TMPDIR"]
        proc = _run_bounded(launch, cwd=root, env=env, timeout=30, limit=CHECK_OUTPUT_LIMIT_BYTES)
        code = proc.returncode
        if code is not None and code < 0:
            obs["signal"] = -code
        else:
            obs["native_exit"] = code
        proof.update(
            stdout=proc.stdout.decode(errors="replace"), stderr=proc.stderr.decode(errors="replace")
        )
        if proc.escaped or proc.timed_out or proc.truncated:
            reason = "escaped" if proc.escaped else "timeout" if proc.timed_out else "truncated"
            return dict(obs, reason=reason)
        if code == 71 and backend == "seatbelt":
            return dict(obs, reason="sandbox_unavailable")
        frames = [x for x in proof["stdout"].splitlines() if x.startswith("HARNESSIE_RESULT ")]
        if len(frames) != 1:
            return dict(obs, reason="missing_report")
        try:
            report = json.loads(frames[0].removeprefix("HARNESSIE_RESULT "))
            proof["report"] = report
            obs.update(interpret(report, code, node, expected, token))
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError):
            return dict(obs, reason="invalid_report")
        return obs
