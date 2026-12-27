"""Exercise the portable Node reader against actual terminal bytes and process exits."""

import hashlib
import json
import os
import runpy
import secrets
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from harness import sandbox

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/compare-pytest"
PRODUCER_VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="requires Node for the independent consumer")

SOURCE = "src/check.py"
TEST = "tests/test_check.py"
CASES = [TEST + "::test_target", TEST + "::test_guard"]
ORIGINAL = "target = False\nguard = True\n"
TESTS = """import check
import pytest

def test_target():
    assert check.target

def test_guard():
    if check.guard is None:
        pytest.skip('unavailable')
    assert check.guard
"""


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def digest(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":")))


def reviewed(candidate, nonce):
    # Compute from the caller's fixture before invoking the CLI. Never obtain
    # the expected request or the caller challenge from the output under test.
    test = {"source": "candidate", "digest": sha(TESTS), "modules": {"check": SOURCE}}
    policy = {
        "adapter": "pytest-3",
        "repeat": "symmetric",
        "network": False,
        "timeout": 30,
        "stream_bytes": 50000,
    }
    return {
        "producer": PRODUCER_VERSION,
        "nonce": nonce,
        "request": {
            "base": digest({SOURCE: sha(ORIGINAL)}),
            "candidate": digest({SOURCE: sha(candidate), TEST: sha(TESTS)}),
            "tests": digest([{TEST: test}, CASES]),
            "policy": digest(policy),
            "dirty": True,
            "test_sources": ["candidate", "candidate"],
        },
        "checks": [{"id": "check-1", "role": "target"}, {"id": "check-2", "role": "guard"}],
    }


def interpret(tmp_path, process, expected):
    # The interpreter and its schema are the only files in the reader's directory.
    reader = tmp_path / "reader"
    reader.mkdir()
    for filename in ("interpret.mjs", "result.schema.json"):
        shutil.copyfile(EXAMPLE / filename, reader / filename)
    script = """
import {readFileSync} from "node:fs";
import {interpretComparison} from "./interpret.mjs";
const [status, request] = process.argv.slice(1);
const result = interpretComparison(readFileSync(0, "utf8"), Number(status), JSON.parse(request));
console.log(JSON.stringify(result));
"""
    output = subprocess.check_output(
        [NODE, "--input-type=module", "-e", script, str(process.returncode), json.dumps(expected)],
        input=process.stdout,
        cwd=reader,
        env={"PATH": os.defpath},
    )
    return json.loads(output)


def test_standalone_controls(tmp_path):
    for name in ("check.mjs", "check-results.mjs"):
        subprocess.run([NODE, EXAMPLE / name], cwd=tmp_path, check=True, env={"PATH": os.defpath})
    help_result = subprocess.run(
        [sys.executable, "-m", "harness.cli", "compare", "--help"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    assert interpret(tmp_path, help_result, reviewed(ORIGINAL, "fresh")) == {
        "valid": False,
        "allow": False,
        "score": None,
    }


@pytest.mark.skipif(sandbox.backend_name() not in ("seatbelt", "bwrap"), reason="requires sandbox")
@pytest.mark.parametrize(
    "target,guard,deliver,exit_code,decision,operational,score",
    [
        (True, True, True, 0, "demonstrated", "complete", 1),
        (True, False, True, 1, "rejected", "complete", 0),
        (True, None, True, 2, "inconclusive", "failed", None),
        (False, None, True, 1, "rejected", "failed", None),
        (True, True, False, 2, "demonstrated", "failed", None),
        (False, True, False, 1, "rejected", "failed", None),
    ],
)
def test_real_process(tmp_path, target, guard, deliver, exit_code, decision, operational, score):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(Path.home()),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    (root / SOURCE).write_text(ORIGINAL)
    for args in (["init", "-q"], ["add", SOURCE], ["commit", "-qm", "Original"]):
        subprocess.run(
            ["git", "-c", "user.name=Example", "-c", "user.email=test@example.invalid", *args],
            cwd=root,
            env=env,
            check=True,
        )
    candidate = f"target = {target}\nguard = {guard}\n"
    expected = reviewed(candidate, secrets.token_hex(16))
    (root / SOURCE).write_text(candidate)
    (root / TEST).write_text(TESTS)
    report = tmp_path / "out"
    if not deliver:
        report.mkdir()
        shutil.copyfile(EXAMPLE / "valid.json", report / "receipt.json")
    # Exercise the Harbor file convention locally. The independent reader
    # is the only interpreter of compare results. No verify exit mapping.
    scorer = runpy.run_path(str(ROOT / "examples/harbor-verifier/tasks/calc-add-mean/tests/score.py"))
    rewards = tmp_path / "verifier"
    scorer["clear_rewards"](rewards)
    scorer["publish_score"](rewards, 1)
    scorer["clear_rewards"](rewards)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "harness.cli",
            "--root",
            str(root),
            "compare",
            "--base",
            "HEAD",
            "--json",
            "--nonce",
            expected["nonce"],
            "--guard",
            CASES[1],
            "--report-dir",
            str(report),
            "--",
            "pytest",
            CASES[0],
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        check=False,
        timeout=90,
    )
    assert proc.returncode == exit_code, proc.stderr
    result = interpret(tmp_path, proc, expected)
    assert result == {
        "valid": True,
        "allow": exit_code == 0,
        "score": score,
        "decision": decision,
        "operational": operational,
        "persisted": deliver,
    }
    if deliver:
        assert json.loads((report / "receipt.json").read_text()) == json.loads(proc.stdout)
        assert f"Exit {exit_code}." in (report / "receipt.md").read_text()
    else:
        assert (report / "receipt.json").read_bytes() == (EXAMPLE / "valid.json").read_bytes()
        assert not (report / "receipt.md").exists()
    scorer["publish_score"](rewards, result["score"])
    assert not (rewards / "reward.json").exists()
    if score is None:
        assert not (rewards / "reward.txt").exists()
    else:
        assert (rewards / "reward.txt").read_text() == f"{score}\n"
