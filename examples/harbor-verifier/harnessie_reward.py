"""Deterministic Harbor verifier helpers. No Harbor dependency."""

from __future__ import annotations

import runpy
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

EXIT_VERIFIED = 0
EXIT_FAILED = 1
EXIT_CANNOT_VERIFY = 2

# Harbor copies only the task tests into the container. Load the same
# standalone scorer here without relying on sys.path or an installed package.
_scorer = runpy.run_path(str(Path(__file__).parent / "tasks/calc-add-mean/tests/score.py"))
clear_rewards = _scorer["clear_rewards"]
write_reward_files = _scorer["write_reward_files"]


# Ignore workspace bytecode even when a same-size edit preserves the mtime.
# -B prevents new writes but alone still reads existing caches.
DEFAULT_CHECKS = (
    "python3 -B -X pycache_prefix=/dev/null -c 'import calc; assert calc.add(2, 3) == 5'",
    ("python3 -B -X pycache_prefix=/dev/null -c \"import calc\nraised = False\ntry:\n    calc.mean([])\n"
     "except ValueError:\n    raised = True\nassert raised\""),
)


def verify_command(workspace: Path, claims: Path, checks: Sequence[str],
                   report_dir: Path, *, python: str = sys.executable) -> list[str]:
    """The exact `harnessie verify` invocation: deterministic checks only, no
    verifier model, so the reward never depends on a model's judgment."""
    argv = [python, "-m", "harness.cli", "verify",
            "--workspace", str(workspace), "--criteria", str(claims),
            "--no-verifier", "--report-dir", str(report_dir)]
    for check in checks:
        argv += ["--check", check]
    return argv


def run_harnessie_verify(workspace: Path, claims: Path, checks: Sequence[str],
                         report_dir: Path, *, python: str = sys.executable,
                         timeout_sec: int = 600) -> int:
    """Run the verifier as a subprocess and return its exit code. A crash or
    timeout of the verifier itself is reported as cannot-verify."""
    try:
        completed = subprocess.run(
            verify_command(workspace, claims, checks, report_dir, python=python),
            capture_output=True, text=True, timeout=timeout_sec, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return EXIT_CANNOT_VERIFY
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "verify-stdout.log").write_text(
        completed.stdout + completed.stderr, encoding="utf-8")
    return completed.returncode if completed.returncode in (
        EXIT_VERIFIED, EXIT_FAILED) else EXIT_CANNOT_VERIFY


def parse_checks(value: str | Sequence[str] | None) -> list[str]:
    """Harbor passes verifier kwargs as strings; several checks arrive
    separated by ` ;; `. A list passes through unchanged."""
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(" ;; ") if part.strip()]
    return [str(item) for item in value]


__all__ = [
    "DEFAULT_CHECKS",
    "EXIT_CANNOT_VERIFY",
    "EXIT_FAILED",
    "EXIT_VERIFIED",
    "clear_rewards",
    "parse_checks",
    "run_harnessie_verify",
    "verify_command",
    "write_reward_files",
]
