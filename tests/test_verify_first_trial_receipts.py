"""The first-trial receipts name the exact fixture bytes they were recorded from.

A recorded verdict is evidence only for the files it hashed. If a fixture
changes, its receipt must be recorded again rather than left describing
different bytes.
"""
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "examples" / "verify-first-trial"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _bindings(trial: Path) -> list[tuple[str, str, str]]:
    """(receipt field, fixture path relative to the trial, recorded digest)."""
    bound: list[tuple[str, str, str]] = []

    local = json.loads((trial / "local-verifier" / "recorded.json").read_text(encoding="utf-8"))
    for relative, digest in local["fixture_sha256"].items():
        bound.append(("local-verifier fixture_sha256", relative, digest))

    action = json.loads((trial / "verify-action" / "recorded.json").read_text(encoding="utf-8"))
    bound.append(("verify-action example_workflow_sha256", "verify-action/verify.yml",
                  action["example_workflow_sha256"]))
    for name, run in action["runs"].items():
        # Only the first revision uses the defective formatter.
        slug = "workspace/slug.py" if name == "broken" else "fix/slug.py"
        sources = {"claims.md": "verify-action/claims.md", "slug.py": slug,
                   "test_slug.py": "workspace/test_slug.py"}
        assert set(run["file_sha256"]) == set(sources), name
        for label, relative in sources.items():
            bound.append((f"verify-action runs.{name}.file_sha256", relative,
                          run["file_sha256"][label]))
        # The live run used a private configuration outside the repository.
        if "model" not in run:
            bound.append((f"verify-action runs.{name}.models_sha256",
                          "verify-action/models-mock.yaml", run["models_sha256"]))
    return bound


def _mismatches(trial: Path) -> list[str]:
    return [f"{field}: {relative}" for field, relative, digest in _bindings(trial)
            if _sha256(trial / relative) != digest]


def test_recorded_receipts_match_committed_fixtures():
    assert _mismatches(TRIAL) == []


def test_every_run_and_fixture_kind_is_bound():
    fields = {field for field, _, _ in _bindings(TRIAL)}
    assert "local-verifier fixture_sha256" in fields
    assert "verify-action example_workflow_sha256" in fields
    for name in ("broken", "strict", "advisory", "live"):
        assert f"verify-action runs.{name}.file_sha256" in fields
    for name in ("broken", "strict", "advisory"):
        assert f"verify-action runs.{name}.models_sha256" in fields
    assert "verify-action runs.live.models_sha256" not in fields


def test_changed_fixture_is_reported_against_each_receipt_that_names_it(tmp_path):
    trial = tmp_path / "verify-first-trial"
    shutil.copytree(TRIAL, trial)
    assert _mismatches(trial) == []

    with (trial / "fix" / "slug.py").open("a", encoding="utf-8") as handle:
        handle.write("\n")

    assert _mismatches(trial) == [
        "local-verifier fixture_sha256: fix/slug.py",
        "verify-action runs.strict.file_sha256: fix/slug.py",
        "verify-action runs.advisory.file_sha256: fix/slug.py",
        "verify-action runs.live.file_sha256: fix/slug.py",
    ]
