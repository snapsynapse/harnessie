"""Offline D01 probe of only the pinned composite Action's Verify step."""

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/verify-pr-claims.yml"
PIN = "598ce695050967a791937059c955aaff75ef1da1"
SHA256 = "9578439fe3a6587b7014dfde4f3ccc7915c2d587d3cc145e2a32c7f52efd2f4b"


def verify_step(repo):
    workflow = yaml.safe_load(WORKFLOW.read_bytes())
    [use] = [s for s in workflow["jobs"]["verify"]["steps"]
             if s.get("uses", "").startswith("snapsynapse/harnessie-verify-action@")]
    if use["uses"].split("@")[1] != PIN or "fail-on-cannot-verify" in use["with"]:
        raise ValueError("Review the workflow pin and strict default before running this probe")
    raw = subprocess.check_output(["git", "-C", repo, "show", f"{PIN}:action.yml"])
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Unexpected action.yml bytes")
    action = yaml.safe_load(raw)
    [step] = [s for s in action["runs"]["steps"] if s.get("id") == "verify"]
    if (action["inputs"]["fail-on-cannot-verify"]["default"] != "true"
            or step["env"]["INPUT_FAIL_ON_CANNOT_VERIFY"] != "${{ inputs.fail-on-cannot-verify }}"):
        raise ValueError("Unexpected policy wiring")
    return step["run"]


def probe(script, strict, code, verdict):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stub = root / "harnessie"
        stub.write_text('#!/bin/sh\n[ "$1" = verify ] || exit 99\nexit "$FIXTURE_EXIT"\n')
        stub.chmod(0o700)
        output = root / "output"
        env = {
            "PATH": tmp + os.pathsep + os.defpath, "FIXTURE_EXIT": str(code),
            "RUNNER_TEMP": tmp, "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(root / "summary"),
            "INPUT_FAIL_ON_CANNOT_VERIFY": str(strict).lower(),
            "INPUT_ALLOW_NETWORK": "false", "INPUT_REPORT_ARTIFACT": "false",
            "INPUT_MAX_STEPS": "20", "INPUT_CHECKS": "true", "CLAIMS_KIND": "criteria",
            "CLAIMS_PATH": "claims.md", "MODELS_PATH": "models.yaml",
        }
        step = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
                              env=env, cwd=root, capture_output=True, check=False, text=True, timeout=10)
        fields = dict(line.split("=", 1) for line in output.read_text().splitlines())
        advisory = code == 2 and not strict
        if (step.returncode != (0 if advisory else code)
                or fields["exit_code"] != str(code) or fields["verdict"] != verdict
                or ("::warning::" in step.stdout) != advisory):
            raise ValueError((strict, code, step, fields))
        print("strict" if strict else "advisory", code, fields["verdict"], step.returncode)


if __name__ == "__main__":
    script = verify_step(sys.argv[1])
    for strict in (True, False):
        for code, verdict in enumerate(("VERIFIED", "FAILED", "CANNOT_VERIFY")):
            probe(script, strict, code, verdict)
