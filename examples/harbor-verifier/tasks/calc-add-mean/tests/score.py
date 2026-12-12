"""Shared by the host verifier and the task's standalone /tests directory."""

import json
import sys
from pathlib import Path


def clear_rewards(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("reward.txt", "reward.json", ".reward.tmp", "harnessie-verify.json"):
        (directory / name).unlink(missing_ok=True)


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate event field")
    return fields


def verified_score(report, code, count):
    """Admit only a fresh checks-only report matching the entire invocation."""
    if type(code) is not int or code not in (0, 1) or count < 1 or report is None:
        return None
    try:
        if not report.is_file() or not report.read_bytes().strip():
            return None
        # In verify 1.5.1 the final proof is written after verify_done. A
        # failure there exits 1, indistinguishable from a clean rejection.
        proof = report.parent / "proofs/trace-metrics.json"
        if not proof.is_file():
            return None
        metrics = json.loads(proof.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
        if (not isinstance(metrics, dict) or type(metrics.get("model_turns")) is not int
                or metrics["model_turns"] != 0):
            return None
        lines = report.with_name("events.jsonl").read_text(encoding="utf-8").splitlines()
        events = [json.loads(line, object_pairs_hook=unique_fields) for line in lines]
        if not events or any(not isinstance(e, dict) for e in events):
            return None
        if [e["kind"] for e in events] != ["check"] * count + ["harness_identity", "verify_done"]:
            return None
        terminal = events[-1]["exit_code"]
        if type(terminal) is not int or terminal != code:
            return None
        failed = False
        for i, event in enumerate(events[:count], 1):
            outcome = event["outcome"]
            if (event["name"] != f"check-{i}"
                    or type(event["attempt"]) is not int or event["attempt"] != 1
                    or outcome not in ("passed", "failed")
                    or event["passed"] is not (outcome == "passed")):
                return None
            failed |= outcome == "failed"
        return int(not failed) if code == int(failed) else None
    except (OSError, ValueError, KeyError):
        return None


def write_reward_files(verifier_dir, exit_code, report_path=None, check_count=0):
    clear_rewards(verifier_dir)
    score = verified_score(report_path, exit_code, check_count)
    diagnostic = {
        "verifier": "harnessie",
        "exit_code": exit_code,
        "outcome": {1: "verified", 0: "failed", None: "cannot_verify"}[score],
        "scored": score is not None,
        "report": str(report_path) if report_path and report_path.is_file() else None,
    }
    (verifier_dir / "harnessie-verify.json").write_text(
        json.dumps(diagnostic, indent=2) + "\n", encoding="utf-8")
    return publish_score(verifier_dir, score)


def publish_score(verifier_dir, score):
    """Publish a validated consumer's score after clear_rewards and a fresh attempt."""
    if score is None:
        return None
    if type(score) is not int or score not in (0, 1):
        raise ValueError("invalid score")
    pending = verifier_dir / ".reward.tmp"
    with pending.open("x", encoding="utf-8") as stream:
        stream.write(f"{score}\n")
    pending.replace(verifier_dir / "reward.txt")
    return {"reward": float(score)}


if __name__ == "__main__":
    directory, status, report, count = sys.argv[1:]
    write_reward_files(Path(directory), int(status), Path(report), int(count))
