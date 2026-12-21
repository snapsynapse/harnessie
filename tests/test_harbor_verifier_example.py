"""The Harbor verifier example: score only complete checks in the current attempt."""

import asyncio
import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness import sandbox

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "harbor-verifier"
TASK = EXAMPLE / "tasks" / "calc-add-mean"

needs_sandbox = pytest.mark.skipif(
    not sandbox.available(),
    reason="no OS sandbox backend: harnessie verify reports cannot-verify by design")


def _load_reward_module():
    spec = importlib.util.spec_from_file_location(
        "harnessie_reward", EXAMPLE / "harnessie_reward.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


reward = _load_reward_module()

GOOD_CALC = (
    "def add(a, b):\n    return a + b\n\n\n"
    "def mean(xs):\n    if not xs:\n        raise ValueError('empty')\n"
    "    return sum(xs) / len(xs)\n")
BAD_CALC = GOOD_CALC.replace("return a + b", "return a - b")


def _events(code, outcomes):
    return [
        *[{"kind": "check", "attempt": 1, "name": f"check-{i}",
           "outcome": outcome, "passed": outcome == "passed"}
          for i, outcome in enumerate(outcomes, 1)],
        {"kind": "harness_identity"},
        {"kind": "verify_done", "exit_code": code},
    ]


def _report(directory, events):
    directory.mkdir(exist_ok=True)
    report = directory / "report.md"
    report.write_text("fixture")
    (directory / "proofs").mkdir(exist_ok=True)
    (directory / "proofs/trace-metrics.json").write_text('{"model_turns": 0}\n')
    (directory / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    return report


def _assert_score(directory, code, score):
    diagnostic = json.loads((directory / "harnessie-verify.json").read_text())
    assert diagnostic["exit_code"] == code
    assert diagnostic["scored"] is (score is not None)
    assert not (directory / "reward.json").exists()
    path = directory / "reward.txt"
    if score is None:
        assert not path.exists()
    else:
        assert path.read_text() == f"{score}\n"


@pytest.mark.parametrize("code,outcomes,score", [
    (0, ["passed", "passed"], 1),
    (1, ["passed", "failed"], 0),
    (2, ["passed", "blocked"], None),
    (1, ["failed", "blocked"], None),
    (1, ["timeout", "failed"], None),
    (1, ["resource", "passed"], None),
    (1, ["passed", "passed"], None),
    (0, ["passed", "failed"], None),
    (0, ["passed"], None),
    (137, ["passed", "passed"], None),
])
def test_reused_directory(tmp_path, code, outcomes, score):
    out = tmp_path / "verifier"
    first = _report(tmp_path / "first", _events(0, ["passed", "passed"]))
    assert reward.write_reward_files(out, 0, first, 2) == {"reward": 1.0}
    (out / "reward.json").write_text('{"reward":1}')
    second = _report(tmp_path / "second", _events(code, outcomes))
    result = reward.write_reward_files(out, code, second, 2)
    assert result == (None if score is None else {"reward": score})
    _assert_score(out, code, score)


@pytest.mark.parametrize("fault", [
    "missing_report", "missing_events", "duplicate", "lost_terminal", "wrong_exit",
    "legacy", "wrong_id", "wrong_passed", "malformed", "duplicate_key",
    "missing_proof", "truncated_proof", "model_turn",
])
def test_incomplete_or_conflicting_evidence_never_scores(tmp_path, fault):
    events = _events(1, ["failed", "passed"])
    if fault == "duplicate":
        events *= 2
    elif fault == "lost_terminal":
        events.pop()
    elif fault == "wrong_exit":
        events[-1]["exit_code"] = 0
    elif fault == "legacy":
        del events[0]["outcome"]
    elif fault == "wrong_id":
        events[0]["name"] = "check-2"
    elif fault == "wrong_passed":
        events[0]["passed"] = True
    report = _report(tmp_path / "attempt", events)
    log = report.with_name("events.jsonl")
    proof = report.parent / "proofs/trace-metrics.json"
    if fault == "missing_report":
        report.unlink()
    elif fault == "missing_proof":
        proof.unlink()
    elif fault == "truncated_proof":
        proof.write_text('{"model_turns": 0')
    elif fault == "model_turn":
        proof.write_text('{"model_turns": 1}')
    elif fault == "missing_events":
        log.unlink()
    elif fault == "malformed":
        log.write_text("{")
    elif fault == "duplicate_key":
        log.write_text(log.read_text().replace('"exit_code": 1', '"exit_code": 0, "exit_code": 1'))
    assert reward.write_reward_files(tmp_path, 1, report, 2) is None
    _assert_score(tmp_path, 1, None)


def test_parse_checks_accepts_harbor_kwarg_strings_and_lists():
    assert reward.parse_checks("a ;; b ;;  ") == ["a", "b"]
    assert reward.parse_checks(["x", "y"]) == ["x", "y"]
    assert reward.parse_checks(None) == []


def test_verify_command_is_deterministic_checks_only(tmp_path):
    argv = reward.verify_command(tmp_path, tmp_path / "c.md", ["true", "false"],
                                 tmp_path / "r", python="py")
    assert argv[:4] == ["py", "-m", "harness.cli", "verify"]
    assert "--no-verifier" in argv
    assert argv.count("--check") == 2


def _run_test_sh(tmp_path, stub_exit, outcomes):
    stub = tmp_path / "stub.sh"
    if outcomes:
        _report(tmp_path / "fixture", _events(stub_exit, outcomes))
    stub.write_text("""#!/bin/sh
set -eu
echo stub args: "$@"
for file in reward.txt reward.json harnessie-verify.json; do
  test ! -e "$HARBOR_VERIFIER_DIR/$file" || exit 77
done
while [ "$1" != --report-dir ]; do shift; done
if [ "$DELIVER" = yes ]; then cp -R "$HARBOR_WORKSPACE"/fixture/* "$2/"; fi
exit "$STATUS"
""")
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    logs = tmp_path / "logs"
    env = {**os.environ, "HARBOR_VERIFIER_DIR": str(logs),
           "HARBOR_WORKSPACE": str(tmp_path), "HARBOR_CLAIMS": str(TASK / "tests" / "claims.md"),
           "HARNESSIE_VERIFY_CMD": str(stub), "STATUS": str(stub_exit),
           "DELIVER": "yes" if outcomes else "no"}
    completed = subprocess.run(["bash", str(TASK / "tests" / "test.sh")], env=env,
                               capture_output=True, check=False, text=True, timeout=60)
    assert completed.returncode == 0, completed.stderr
    return logs


@pytest.mark.parametrize("code,outcomes,score", [
    (1, ["failed", "passed"], 0), (2, ["blocked", "passed"], None),
    (1, ["failed", "blocked"], None), (1, None, None), (0, None, None), (3, None, None),
])
def test_in_sandbox_script_reuse(tmp_path, code, outcomes, score):
    logs = _run_test_sh(tmp_path, 0, ["passed", "passed"])
    _assert_score(logs, 0, 1)
    (logs / "reward.json").write_text('{"reward":1}')
    _run_test_sh(tmp_path, code, outcomes)
    _assert_score(logs, code, score)
    log = (logs / "harnessie-verify.log").read_text()
    assert "--no-verifier" in log and log.count("--check") == 2
    assert all(check in log for check in reward.DEFAULT_CHECKS)


@needs_sandbox
def test_task_scores_current_source_with_stale_bytecode(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "calc.py"
    logs = tmp_path / "logs"
    launcher = tmp_path / "verify"
    launcher.write_text('#!/bin/sh\nexec "$PYTHON" -m harness.cli verify "$@"\n')
    launcher.chmod(0o700)
    env = {**os.environ, "PYTHON": sys.executable, "HARNESSIE_VERIFY_CMD": str(launcher),
           "HARBOR_WORKSPACE": str(workspace), "HARBOR_VERIFIER_DIR": str(logs),
           "HARBOR_CLAIMS": str(TASK / "tests/claims.md")}
    for calc, code in [(GOOD_CALC, 0), (BAD_CALC, 1)]:
        source.write_text(calc)
        os.utime(source, (1700000000, 1700000000))
        if code == 0:
            # Same mtime and byte count make this .pyc valid for the next source too.
            subprocess.run(["python3", "-E", "-m", "py_compile", "calc.py"],
                           cwd=workspace, check=True)
        subprocess.run(["bash", TASK / "tests/test.sh"], env=env, cwd=ROOT,
                       check=True, timeout=60)
        _assert_score(logs, code, 1 - code)


def test_task_files_are_executable_and_complete():
    for name in ("tests/test.sh", "solution/solve.sh"):
        mode = (TASK / name).stat().st_mode
        assert mode & stat.S_IXUSR, f"{name} is not executable"
    for name in ("instruction.md", "task.toml", "environment/Dockerfile",
                 "tests/claims.md"):
        assert (TASK / name).is_file(), name


@needs_sandbox
@pytest.mark.parametrize("calc,expected", [(GOOD_CALC, 0), (BAD_CALC, 1)])
def test_real_verify_scores_good_and_bad_workspaces(tmp_path, calc, expected):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "calc.py").write_text(calc, encoding="utf-8")
    checks = reward.DEFAULT_CHECKS
    code = reward.run_harnessie_verify(workspace, TASK / "tests" / "claims.md", checks,
                                       tmp_path / "report", python=sys.executable)
    assert code == expected
    result = reward.write_reward_files(tmp_path / "v", code, tmp_path / "report/report.md", 2)
    assert result == {"reward": float(code == 0)}
    _assert_score(tmp_path / "v", code, 1 - code)


@needs_sandbox
def test_rejection_with_failed_final_proof_is_unscored(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    report = tmp_path / "attempt"
    # verify_done precedes the last proof write. An uncaught write error and
    # a normal rejection both exit 1, even though only one run is complete.
    (report / "proofs/trace-metrics.json").mkdir(parents=True)
    code = reward.run_harnessie_verify(workspace, TASK / "tests/claims.md", ["false"], report)
    events = [json.loads(line) for line in (report / "events.jsonl").read_text().splitlines()]
    assert events[0]["outcome"] == "failed"
    assert events[-1]["kind"] == "verify_done"
    assert events[-1]["exit_code"] == code == 1
    assert (report / "report.md").is_file()
    assert reward.write_reward_files(tmp_path, code, report / "report.md", 1) is None
    _assert_score(tmp_path, 1, None)


def test_real_verify_with_no_checks_is_cannot_verify(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "calc.py").write_text(GOOD_CALC, encoding="utf-8")
    code = reward.run_harnessie_verify(workspace, TASK / "tests" / "claims.md", [],
                                       tmp_path / "report", python=sys.executable)
    assert code == 2
    assert reward.write_reward_files(tmp_path / "v", code) is None
    assert not (tmp_path / "v" / "reward.txt").exists()


@needs_sandbox
@pytest.mark.parametrize("checks,code", [
    (["true", "missing-d01-program"], 2), (["false", "missing-d01-program"], 1),
])
def test_real_verify_reuse(tmp_path, checks, code):
    ws = tmp_path / "workspace"
    ws.mkdir()
    for i, (commands, expected, score) in enumerate([(["true"], 0, 1), (checks, code, None)]):
        directory = tmp_path / str(i)
        status = reward.run_harnessie_verify(ws, TASK / "tests/claims.md", commands, directory)
        assert status == expected
        reward.write_reward_files(tmp_path, status, directory / "report.md", len(commands))
        _assert_score(tmp_path, expected, score)


def test_host_verifier_reuse_with_harbor(tmp_path):
    pytest.importorskip("harbor.verifier.base")
    sys.path.insert(0, str(EXAMPLE))
    try:
        spec = importlib.util.spec_from_file_location(
            "harnessie_verifier", EXAMPLE / "harnessie_verifier.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(EXAMPLE))
    assert len(module.DEFAULT_CHECKS) == 2

    class Environment:
        async def download_dir(self, workspace, target):
            assert not (tmp_path / "reward.txt").exists()
            assert not (tmp_path / "reward.json").exists()
            (target / "calc.py").write_text(GOOD_CALC)

    verifier = module.HarnessieVerifier(
        task=SimpleNamespace(paths=SimpleNamespace(tests_dir=TASK / "tests")),
        trial_paths=SimpleNamespace(verifier_dir=tmp_path), environment=Environment())
    if sandbox.available():
        for checks, code, score in [
            (module.DEFAULT_CHECKS, 0, 1), (["missing-d01-program"], 2, None),
            (["true"], 0, 1), (["false", "missing-d01-program"], 1, None),
            (["false"], 1, 0),
        ]:
            verifier.checks = checks
            result = asyncio.run(verifier.verify())
            assert result.rewards == (None if score is None else {"reward": score})
            _assert_score(tmp_path, code, score)
    (tmp_path / "reward.json").write_text('{"reward":1}')
    verifier.claims = "unavailable"
    assert asyncio.run(verifier.verify()).rewards is None
    _assert_score(tmp_path, 2, None)


def test_task_base_images_are_pinned_by_digest():
    lines = (TASK / "environment/Dockerfile").read_text(encoding="utf-8").splitlines()
    images = [line.split()[1] for line in lines if line.upper().startswith("FROM ")]
    assert images
    for image in images:
        name, _, digest = image.partition("@sha256:")
        assert name and len(digest) == 64 and set(digest) <= set("0123456789abcdef"), image


@pytest.mark.parametrize("shell", ["bash", "/bin/bash"])
def test_in_sandbox_script_never_fetches_an_installer(tmp_path, shell):
    """Without uv in the image the task stays unscored. It downloads nothing."""
    if not Path(shell).exists() and shell != "bash":
        pytest.skip(f"{shell} is not present")
    tools = tmp_path / "bin"
    tools.mkdir()
    fetched = tmp_path / "fetched"
    for name in ("curl", "wget"):
        fake = tools / name
        fake.write_text(f'#!/bin/sh\necho "$0 $*" >> "{fetched}"\n')
        fake.chmod(0o700)
    (tools / "python3").symlink_to(sys.executable)
    path = f"{tools}:/usr/bin:/bin"
    for name in ("uv", "uvx"):
        if any((Path(d) / name).exists() for d in ("/usr/bin", "/bin")):
            pytest.skip(f"{name} is installed in a system directory")
    logs = tmp_path / "logs"
    env = {"PATH": path, "HOME": str(tmp_path), "HARBOR_VERIFIER_DIR": str(logs),
           "HARBOR_WORKSPACE": str(tmp_path), "HARBOR_CLAIMS": str(TASK / "tests/claims.md")}
    completed = subprocess.run([shell, str(TASK / "tests/test.sh")], env=env,
                               capture_output=True, check=False, text=True, timeout=60)
    assert completed.returncode == 0, completed.stderr
    assert not fetched.exists(), fetched.read_text()
    _assert_score(logs, 2, None)
