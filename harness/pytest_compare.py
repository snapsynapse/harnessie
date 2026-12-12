"""Experimental local transition check. Legacy command comparisons remain separate."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from . import __version__, sandbox
from .compare_runner import attempt
from .compare_sources import Refusal, capture, fingerprint
from .quarantine import find_secrets

REJECTIONS = {"existing_failure", "regression", "candidate_failure"}
TERMINAL = {
    "pytest_unavailable",
    "sandbox_unavailable",
    "escaped",
    "cleanup_failed",
    "launch_failed",
}
SCOPE = "Only the selected examples were checked. Generalization is unassessed."
POLICY = {"adapter": "pytest-2", "repeat": "symmetric", "network": False, "timeout": 30}


def classify(row):
    base, candidate = row["base"], row["candidate"]
    for side in (base, candidate):
        if not side or any(x["outcome"] == "unknown" for x in side):
            return "incomplete"
        if len({(x["outcome"], x["assertion"]) for x in side}) > 1:
            return "unstable"
    old, new = base[0], candidate[0]
    twice = len(base) == len(candidate) == 2
    if new["outcome"] == "assertion":
        if not twice:
            return "incomplete"
        if old["outcome"] == "passed":
            return "regression"
        return "existing_failure" if old["assertion"] == new["assertion"] else "candidate_failure"
    if old["outcome"] == "passed":
        return "guard_preserved" if row["role"] == "guard" else "already_passed"
    if row["role"] == "guard":
        return "guard_not_established"
    return "transition" if twice else "incomplete"


def _run(nodes, python, inputs, copies, checks, private, errors):
    for i, node in enumerate(nodes):
        checks.append(
            {
                "id": f"check-{i + 1}",
                "role": "target" if i == 0 else "guard",
                "base": [],
                "candidate": [],
                "reason": "incomplete",
            }
        )
    for side in ("base", "candidate", "candidate", "base"):
        for node, row in zip(nodes, checks):
            modules = inputs["tests"][node.split("::")[0]]["modules"]
            proof = {"side": side, "check": row["id"]}
            private["runs"].append(proof)
            try:
                obs = attempt(python, copies[side], node, modules, private["root"], proof)
            except Refusal:
                raise
            except (OSError, sandbox.SandboxUnavailable) as exc:
                proof["error"] = str(exc)
                errors.append("launch_failed")
                return
            row[side].append(obs)
            if obs["outcome"] == "unknown":
                errors.append(obs["reason"])
                if obs["reason"] == "warning_limit":
                    errors.append("warning_policy_changed")
                if obs["reason"] in TERMINAL:
                    return
        if side == "candidate" and len(checks[0]["candidate"]) == 1 and not _repeat(checks):
            return


def _repeat(checks):
    # Confirm independent rejections too. Guards repeat with the target.
    target = checks[0]
    return any(r["candidate"][0]["outcome"] == "assertion" for r in checks) or (
        target["base"][0]["outcome"] == "assertion"
        and target["candidate"][0]["outcome"] == "passed"
    )


def _decide(record, errors, persisted):
    rows = record["checks"]
    rejected = any(r["reason"] in REJECTIONS for r in rows)
    complete = bool(rows) and all(r["reason"] in ("transition", "guard_preserved") for r in rows)
    code = 1 if rejected else 0 if complete and persisted and not errors else 2
    observed = any(x["outcome"] != "unknown" for r in rows for x in r["base"] + r["candidate"])
    if rejected:
        status = "rejected"
    elif complete:
        status = "demonstrated"
    else:
        status = "inconclusive" if observed else "not_evaluated"
    record["gate"]["status"] = status
    action = "review_example" if code == 0 else "inspect_failure" if rejected else "check_setup"
    if rows and rows[0]["reason"] == "already_passed" and not rejected:
        action = "choose_reproducer"
    if "unstable" in errors:
        action = "investigate_repeats"
    if {"wrong_import", "unknown_import", "no_project_import"} & set(errors):
        action = "check_import_path"
    if "publication_failed" in errors:
        action = "choose_new_destination"
    record.update(
        exit_code=code,
        next_action=action,
        receipt_persisted=persisted,
        finished=datetime.now(UTC).isoformat(),
        operational={"status": "failed" if errors else "complete", "errors": sorted(set(errors))},
    )


DESCRIPTIONS = {
    "transition": "The same assertion failed twice on the original. The example passed twice on the candidate.",
    "guard_preserved": "The guard passed on both versions.",
    "already_passed": "The target already passed on the original.",
    "existing_failure": "The same assertion still fails on both versions.",
    "regression": "The guard or target passed before the change and now fails.",
    "candidate_failure": "The candidate repeatedly failed a different assertion.",
    "guard_not_established": "The guard failed on the original. Preservation is unproved.",
    "unstable": "The repeats disagreed.",
    "incomplete": "The comparison lacks usable evidence.",
}
ACTIONS = {
    "review_example": "Decide whether the example covers the requirement.",
    "inspect_failure": "Inspect the failing assertion in the private evidence.",
    "choose_reproducer": "Choose an input that reproduced the original problem.",
    "investigate_repeats": "Check fixtures and state that can change between runs.",
    "check_import_path": "Use a direct import from a flat or src layout and remove external path overrides.",
    "choose_new_destination": "Choose a new directory under a writable parent outside the project.",
    "check_setup": "Check the project interpreter, pytest installation, selected test and fixtures.",
}


def readable(record):
    lines = [f"# Selected pytest comparison ({record['gate']['status']})", "", SCOPE, ""]
    for row in record["checks"]:
        sides = [", ".join(x["reason"] for x in row[k]) or "not run" for k in ("base", "candidate")]
        lines.append(
            f"- {row['id']} ({row['role']}) {DESCRIPTIONS[row['reason']]} "
            f"Original ({sides[0]}). Candidate ({sides[1]})."
        )
    if record["operational"]["errors"]:
        lines.extend(
            ["", "Operational issues include " + ", ".join(record["operational"]["errors"]) + "."]
        )
    action = record["next_action"]
    lines += [
        "",
        f"Exit {record['exit_code']}. {ACTIONS[action]} ({action})",
        "Review the private proof before sharing. A person decides whether the requirement is met.",
    ]
    return "\n".join(lines) + "\n"


def publish(dest, record, private):
    if os.path.lexists(dest):
        raise FileExistsError
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".compare-") as tmp:
        stage = Path(tmp)
        (stage / "private").mkdir(mode=0o700)
        (stage / "private/evidence.json").write_text(json.dumps(private, indent=2) + "\n")
        (stage / "receipt.json").write_text(json.dumps(record, indent=2) + "\n")
        (stage / "receipt.md").write_text(readable(record), encoding="utf-8")
        if os.path.lexists(dest):
            raise FileExistsError
        stage.rename(dest)


def compare(args):
    invocation = uuid4().hex
    record = {
        "schema": "harnessie.compare/1-experimental",
        "producer": __version__,
        "command": "compare",
        "invocation_id": invocation,
        "nonce": None,
        "request": None,
        "checks": [],
        "gate": {
            "predicate": "pytest_assertion_transition",
            "scope": "selected_examples",
            "generalization": "unassessed",
        },
    }
    private = {"runs": [], "policy": POLICY}
    errors = []
    destination = None
    try:
        root = Path(args.root).resolve(strict=True)
        if args.nonce is not None and (
            find_secrets(args.nonce) or not re.fullmatch("[A-Za-z0-9_-]{1,96}", args.nonce)
        ):
            raise Refusal("invalid_nonce")
        record["nonce"] = args.nonce
        if (
            args.before
            or args.after
            or args.label
            or args.check
            or not args.base
            or len(args.selection) != 3
            or args.selection[:2] != ["--", "pytest"]
        ):
            raise Refusal("select_named_test")
        dest = args.report_dir or root.parent / ("harnessie-" + invocation)
        if (
            dest.is_symlink()
            or dest.resolve().is_relative_to(root)
            or root.is_relative_to(dest.resolve())
        ):
            raise Refusal("unsafe_destination")
        if Path(tempfile.gettempdir()).resolve().is_relative_to(root):
            raise Refusal("unsafe_scratch")
        nodes = [args.selection[2], *(args.guard or [])]
        python = (args.python or Path(sys.executable)).absolute()
        if not python.is_file() or not os.access(python, os.X_OK):
            raise Refusal("check_interpreter")
        inputs, copies = capture(root, args.base, args.candidate, nodes)
        private.update(manifest=inputs, python=str(python), root=str(root))
        record["request"] = {
            "base": fingerprint(inputs["base"]),
            "candidate": fingerprint(inputs["candidate"]),
            "tests": fingerprint([inputs["tests"], nodes]),
            "policy": fingerprint(POLICY),
            "dirty": inputs["state"]["dirty"],
            "test_sources": [inputs["tests"][n.split("::")[0]]["source"] for n in nodes],
        }
        destination = dest.resolve()
        source = inputs["state"]["head"][:12] if args.candidate else "working files"
        print(
            f"Base {inputs['base_commit'][:12]}, candidate {source}. Selected {nodes!r}. "
            "Working bytes override staged content for local comparisons. "
            f"Excluded ignored files and {inputs['state'].get('omitted_untracked', 0)} other untracked files. "
            f"Reviewed test sources {record['request']['test_sources']}. "
            f"Fresh temporary copies, network denied. Interpreter {python}. Receipt {destination}.",
            file=sys.stderr,
        )
        _run(nodes, python, inputs, copies, record["checks"], private, errors)
        environments = {r["environment"] for r in private["runs"] if "environment" in r}
        if len(environments) > 1:
            raise Refusal("runner_drift")
        if capture(root, args.base, args.candidate, nodes)[0] != inputs:
            raise Refusal("source_drift")
    except Exception as exc:  # noqa: BLE001 - return a closed terminal record on unexpected errors
        error = str(exc) if isinstance(exc, Refusal) else "comparison_failed"
        errors.append(error)
        private["error"] = repr(exc)
        for row in record["checks"]:
            for obs in row["base"] + row["candidate"]:
                obs.update(outcome="unknown", reason="invalidated")
    for row in record["checks"]:
        row["reason"] = classify(row)
        if row["reason"] == "unstable":
            errors.append("unstable")
    _decide(record, errors, destination is not None)
    if destination is not None:
        try:
            publish(destination, record, private)
        except OSError:
            errors.append("publication_failed")
            _decide(record, errors, False)
    if not record["receipt_persisted"]:
        print("No new receipt was published. " + ACTIONS[record["next_action"]], file=sys.stderr)
    print(json.dumps(record) if args.json else readable(record))
    return record["exit_code"]
