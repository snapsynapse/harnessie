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

from . import __version__
from .compare_runner import ATTEMPT_TIMEOUT, attempt
from .compare_sources import Refusal, capture, fingerprint
from .quarantine import find_secrets
from .verify import CHECK_OUTPUT_LIMIT_BYTES

REJECTIONS = {"existing_failure", "regression", "candidate_failure"}
TERMINAL = {
    "pytest_unavailable",
    "sandbox_unavailable",
    "escaped",
    "cancelled",
    "timeout",
    "truncated",
    "signal",
    "interrupted",
    "launch_failed",
}
SCOPE = "This result covers only the selected examples. Generalization is unassessed."
POLICY = {
    "adapter": "pytest-3",
    "repeat": "symmetric",
    "network": False,
    "timeout": ATTEMPT_TIMEOUT,
    "stream_bytes": CHECK_OUTPUT_LIMIT_BYTES,
}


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
    baseline_sites = {}
    for index, side in enumerate(("base", "candidate", "candidate", "base")):
        for node, row in zip(nodes, checks):
            # Only the first pair decides eligibility. Never retry a blocked check
            # just because a different check requires confirmation.
            if index >= 2 and any(row[k][0]["outcome"] == "unknown" for k in ("base", "candidate")):
                continue
            modules = inputs["tests"][node.split("::")[0]]["modules"]
            proof = {"side": side, "check": row["id"]}
            private["runs"].append(proof)
            obs = attempt(python, copies[side], node, modules, private["root"], proof)
            if obs["outcome"] in ("assertion", "passed"):
                sites = set(proof["report"]["assertions"])
                if index == 0:
                    baseline_sites[row["id"]] = sites
                elif obs["outcome"] == "passed" and not sites.issuperset(
                    baseline_sites.get(row["id"], set())
                ):
                    obs.update(outcome="unknown", reason="assertion_not_reached")
            row[side].append(obs)
            if obs["outcome"] == "unknown":
                errors.append(obs["reason"])
                if obs["reason"] == "warning_limit":
                    errors.append("warning_policy_changed")
            if "cleanup_error" in proof:
                if proof.get("cleanup_cancelled"):
                    errors.append("cancelled")
                errors.append("cleanup_failed")
                return
            if obs["reason"] in TERMINAL:
                return
        if index == 1 and not _repeat(checks):
            return


def _repeat(checks):
    # Confirm independent rejections too. Guards repeat with the target.
    target = checks[0]
    return any(
        r["base"][0]["outcome"] != "unknown" and r["candidate"][0]["outcome"] == "assertion"
        for r in checks
    ) or (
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
    if not rejected and set(errors) & {
        "test_changed",
        "test_missing_or_ignored",
        "skipped",
        "no_tests",
        "deselected",
        "expected_failure",
        "unexpected_pass",
        "assertion_not_reached",
        "unverified_assertion",
        "trace_unavailable",
    }:
        action = "check_selection"
    if set(errors) & {"timeout", "truncated", "snapshot_limit", "escaped"}:
        action = "review_limits"
    if set(errors) & {"cancelled", "interrupted", "signal"}:
        action = "review_stop"
    if "cleanup_failed" in errors:
        action = "inspect_cleanup"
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
    "transition": "The same assertion failed on both original runs.",
    "guard_preserved": "This guard held.",
    "already_passed": "The original already passed.",
    "existing_failure": "The same assertion still fails.",
    "regression": "A previously passing check now fails.",
    "candidate_failure": "The failure fingerprint changed.",
    "guard_not_established": "The original failed this guard.",
    "unstable": "The repeats disagreed.",
    "incomplete": "Insufficient evidence.",
}
ACTIONS = {
    "review_example": "Decide whether the example covers the requirement.",
    "inspect_failure": "Inspect the failing assertion in the private evidence.",
    "choose_reproducer": "Choose an input that reproduced the original problem.",
    "investigate_repeats": "Check fixtures and state that can change between runs.",
    "check_import_path": "Use a direct import from a flat or src layout and remove external path overrides.",
    "choose_new_destination": "Choose a new directory under a writable parent outside the project.",
    "check_selection": "Use the same enabled test on both sides. Put its assertion on a separate line and check for early returns.",
    "review_limits": "Inspect the bounded output and running time before deciding whether to run again.",
    "review_stop": "Check why execution stopped before starting another comparison.",
    "inspect_cleanup": "Inspect the private evidence for the temporary directory and verify its cleanup.",
    "check_setup": "Check the project interpreter, pytest installation, selected test and fixtures.",
}


SETUP_HINTS = {
    "check_interpreter": "Pass --python with the path to an executable project Python. Keep its virtual environment link.",
    "launch_failed": "Check that --python points to a runnable project interpreter visible inside the sandbox. On Linux, keep virtual environments outside /tmp.",
    "pytest_unavailable": "Pass --python with a trusted project interpreter that can import pytest. Check it with python -I -m pytest --version.",
    "unsupported_entry": "Use a small project with regular, non-executable files. Check for links, submodules and unresolved Git conflicts.",
    "unsafe_link": "Use a regular file inside the project. A linked input cannot establish snapshot identity.",
    "unsupported_path": "Use a minimal project without credential paths, caches, compiled modules or unsafe filenames.",
    "credential_detected": "Prepare a separate, sanitized fixture without credentials. Keep the original data private.",
    "custom_discovery": "Use a separate fixture without custom pytest options or discovery rules.",
    "invalid_configuration": "Check the tracked project configuration for invalid TOML, INI or UTF-8.",
    "configuration_changed": "Compare under identical configuration and fixtures. Isolate the implementation change.",
    "unreviewed_configuration": "Use a fixture without untracked or ignored test configuration.",
    "ambiguous_import": "Check for competing flat and src modules. The imported module must exist at one path on both sides.",
    "no_project_import": "Import a project module directly in the selected test.",
    "invalid_test": "Check the selected test file for Python syntax errors.",
    "separate_test": "Keep only imports, test functions and an optional module docstring in a candidate-only test file.",
    "select_named_test": "Supply --base HEAD and one relative test node after -- pytest, such as tests/test_slug.py::test_accents.",
    "use_git_root": "Run the comparison from the top-level Git project directory.",
    "git_input": "Check the local Git repository and confirm that the requested commits are available locally.",
    "unsafe_destination": "Choose a new receipt directory with an existing parent outside the project.",
    "sandbox_unavailable": "Use an environment with an admitted Seatbelt or bubblewrap sandbox.",
    "source_drift": "Wait for edits to finish and review both inputs again before comparing.",
}


def _guidance(record):
    action = record["next_action"]
    if action == "check_setup":
        for error in record["operational"]["errors"]:
            if error in SETUP_HINTS:
                return SETUP_HINTS[error]
    return ACTIONS[action]


def _attempts(observations):
    if not observations:
        return "Not run"
    outcomes = {"passed": "Passed", "assertion": "Assertion failed"}
    labels = [outcomes.get(o["outcome"], f"Unknown (`{o['reason']}`)") for o in observations]
    if len(labels) == 2 and labels[0] == labels[1]:
        return labels[0] + " twice"
    return ", ".join(labels)


def readable(record):
    code = record["exit_code"]
    run = record["operational"]
    title = {
        0: "The selected test caught the change",
        1: "A required check failed",
        2: "The comparison was inconclusive",
    }[code]
    if run["status"] == "failed":
        title = "Rejected, run incomplete" if code == 1 else "Comparison incomplete"
    delivery = "saved" if record["receipt_persisted"] else "not saved"
    lines = [
        f"# {title}",
        "",
        "| Evidence | Run | Receipt |",
        "|---|---|---|",
        f"| {record['gate']['status']} | {run['status']} | {delivery} |",
    ]
    if run["errors"]:
        lines.extend(["", "Operational issues include " + ", ".join(run["errors"]) + "."])
    if record["checks"]:
        lines.extend(
            [
                "",
                "| Check | Role | Test source | Original | Candidate | Interpretation |",
                "|---|---|---|---|---|---|",
            ]
        )
        sources = record["request"]["test_sources"]
        for i, row in enumerate(record["checks"]):
            lines.append(
                f"| {row['id']} | {row['role'].title()} | {sources[i].title()} | "
                f"{_attempts(row['base'])} | {_attempts(row['candidate'])} | "
                f"{DESCRIPTIONS[row['reason']]} |"
            )
        if "candidate" in sources:
            lines.extend(["", "Candidate-only tests were copied unchanged to both versions."])
    action = record["next_action"]
    lines += [
        "",
        f"Exit {code}. {_guidance(record)} (`{action}`)",
        "",
        SCOPE + " A person decides whether the requirement is met.",
        "",
        f"Invocation `{record['invocation_id']}`.",
    ]
    if record["receipt_persisted"]:
        lines[-1] += " Review private evidence before sharing."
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
    except KeyboardInterrupt:
        errors.append("cancelled")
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
        except (OSError, KeyboardInterrupt) as exc:
            if isinstance(exc, KeyboardInterrupt):
                errors.append("cancelled")
            errors.append("publication_failed")
            _decide(record, errors, False)
    if not record["receipt_persisted"]:
        print("No new receipt was published. " + _guidance(record), file=sys.stderr)
    elif args.json and record["exit_code"]:
        print(_guidance(record), file=sys.stderr)
    print(json.dumps(record) if args.json else readable(record))
    return record["exit_code"]
