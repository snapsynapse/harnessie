import json
import shutil
from pathlib import Path

import pytest

from harness import comparison
from harness.cli import main
from harness.verify import CheckResult
from harness.sandbox import available


@pytest.mark.parametrize("old,new,expected", [
    ("passed", "passed", 2), ("failed", "passed", 0),
    ("failed", "failed", 1), ("passed", "failed", 1),
    ("blocked", "passed", 2), ("failed", "blocked", 2),
    ("timeout", "passed", 2), ("passed", "resource", 1),
])
def test_compare(tmp_path, monkeypatch, old, new, expected):
    before, after, out = [tmp_path / name for name in ("old", "new", "out")]
    before.mkdir()
    after.mkdir()

    def checks(commands, workspace, proofs, events, attempt, allow_network):
        assert not allow_network
        status = old if workspace == before else new
        return [CheckResult("check-1", status == "passed", "private", outcome=status)]

    monkeypatch.setattr(comparison, "run_checks", checks)
    code, _ = comparison.compare_workspaces(before, after, ["private command"], out)
    assert code == expected
    receipt = json.loads((out / "receipt.json").read_text())
    assert receipt["exit_code"] == expected
    for path in out.glob("receipt.*"):
        assert "private" not in path.read_text() and str(tmp_path) not in path.read_text()
    with pytest.raises(FileExistsError):
        comparison.compare_workspaces(before, after, ["true"], out)
    with pytest.raises(ValueError):
        comparison.compare_workspaces(before, after, ["true"], before / "out")


def test_cafe(tmp_path):
    if not available():
        pytest.skip("requires sandbox")
    source = Path(__file__).resolve().parents[1] / "examples/verify-first-trial"
    for name, folder in [("before", "fix"), ("after", "untested-claim/fix")]:
        dest = tmp_path / name
        dest.mkdir()
        for item in (folder + "/slug.py", "workspace/test_slug.py", "untested-claim/test_accents.py"):
            shutil.copy(source / item, dest)
    out = tmp_path / "out"
    assert main(["compare", "--before", str(tmp_path / "before"), "--after", str(tmp_path / "after"),
                 "--check", "python3 -m unittest test_slug", "--check", "python3 -m unittest test_accents",
                 "--label", "Basic formatting", "--label", "Keep the e in Café",
                 "--report-dir", str(out)]) == 0
    rows = json.loads((out / "receipt.json").read_text())["checks"]
    assert "Keep the e in Café" in (out / "receipt.md").read_text()
    assert [r["before"] for r in rows] == ["passed", "failed"]
    assert all(r["after"] == "passed" for r in rows)
