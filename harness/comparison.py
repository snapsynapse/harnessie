"""Offline comparison of operator-selected commands in two prepared workspaces."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .events import EventLog
from .memory import ProofStore
from .verify import CHECK_FAILED, CHECK_FAILED_OUTCOMES, CHECK_PASSED, Check, run_checks

_TRANSITIONS = {
    (CHECK_FAILED, CHECK_PASSED): "Failed before, passed after",
    (CHECK_PASSED, CHECK_PASSED): "Passed both times",
    (CHECK_PASSED, CHECK_FAILED): "New failure",
    (CHECK_FAILED, CHECK_FAILED): "Failed both times",
}


def compare_workspaces(before: Path, after: Path, commands: list[str],
                       report: Path, labels: list[str] | None = None) -> tuple[int, str]:
    before, after = before.resolve(), after.resolve()
    if not before.is_dir() or not after.is_dir():
        raise ValueError("Both workspaces must exist.")
    if before.is_relative_to(after) or after.is_relative_to(before) or before.samefile(after):
        raise ValueError("Use separate, non-overlapping workspaces.")
    if report.is_symlink() or any(report.resolve().is_relative_to(p) for p in (before, after)):
        raise ValueError("Choose a new report directory outside both workspaces.")
    if not commands or any(not c.strip() for c in commands):
        raise ValueError("Provide at least one nonempty check.")
    if labels is not None and (len(labels) != len(commands) or any(
            not label.strip() or len(label) > 100 or
            any(not (c.isalnum() or c in " .,-") for c in label) for label in labels)):
        raise ValueError("Give one public label per check, up to 100 letters, digits, spaces, periods, commas or hyphens.")
    report.mkdir(mode=0o700, parents=True, exist_ok=False)
    report = report.resolve()
    checks = [Check(f"check-{i}", cmd) for i, cmd in enumerate(commands, 1)]
    sides = []
    for label, workspace in (("before", before), ("after", after)):
        folder = report / label
        folder.mkdir()
        results = run_checks(checks, workspace, ProofStore(folder), EventLog(folder, echo=False),
                             attempt=1, allow_network=False)
        sides.append({r.name: r.outcome for r in results})
        if any(r.terminal for r in results):
            break
    if len(sides) == 1:
        sides.append({})
    rows = []
    for i, check in enumerate(checks):
        old, new = (side.get(check.name, "not run") for side in sides)
        rows.append(dict(check=check.name, label=labels[i] if labels else check.name, before=old, after=new,
                         result=_TRANSITIONS.get((old, new), "Incomplete comparison")))
    if any(r["after"] in CHECK_FAILED_OUTCOMES for r in rows):
        code, title = 1, "A check failed after the change"
    elif any((r["before"], r["after"]) not in _TRANSITIONS for r in rows):
        code, title = 2, "Comparison incomplete"
    elif not any(r["before"] == CHECK_FAILED for r in rows):
        code, title = 2, "All checks passed twice. No change demonstrated"
    else:
        code, title = 0, "A failing command now passes. All after checks passed"
    scope = ("Check the original failure and confirm the tests and environment match. "
             "Identical commands can run different tests. Written claims were not assessed.")
    receipt = dict(generated=datetime.now(timezone.utc).isoformat(), summary=title,
                   exit_code=code, scope=scope, checks=rows)
    # Keep commands, paths and captured output in the private proof directories.
    payload = json.dumps(receipt, indent=2) + "\n"
    (report / "receipt.json").write_text(payload, encoding="utf-8")
    lines = [f"# {title}", "", scope, "", receipt["generated"], "",
             "| Check | Before | After | Observation |", "|---|---|---|---|"]
    lines.extend("| {label} | {before} | {after} | {result} |".format(**row) for row in rows)
    lines += ["", f"Exit {code}. Checks only. Network denied. No model used.",
              "", "Receipt JSON SHA-256 " + hashlib.sha256(payload.encode()).hexdigest()]
    (report / "receipt.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return code, f"{title}\n{scope}\n{report / 'receipt.md'}"
