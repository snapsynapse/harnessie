#!/usr/bin/env python3
"""Require the native run-record confinement cases to execute and pass."""

from __future__ import annotations

import argparse
import json

import pytest

from harness import sandbox

REQUIRED_CASES = (
    "tests/test_sandbox.py::test_worker_interpreter_cannot_read_run_records",
    "tests/test_sandbox.py::test_gate_check_cannot_read_run_records",
    "tests/test_runner_observation.py::test_shell_cannot_pull_the_narrative_into_context_under_the_real_sandbox",
)


class CaseResults:
    def __init__(self) -> None:
        self.outcomes: dict[str, str] = {}

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.when == "call" or not report.passed:
            self.outcomes[report.nodeid] = report.outcome


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=("bwrap", "seatbelt"))
    expected = parser.parse_args().backend
    backend = sandbox.backend_name()
    if backend != expected or not sandbox.hiding_available():
        print(json.dumps({"backend": backend, "required_backend": expected, "status": "unavailable"}))
        return 1

    results = CaseResults()
    status = pytest.main(["-q", "-rA", *REQUIRED_CASES], plugins=[results])
    outcomes = {case: results.outcomes.get(case, "missing") for case in REQUIRED_CASES}
    print(json.dumps({"backend": backend, "cases": outcomes}, sort_keys=True))
    all_passed = all(result == "passed" for result in outcomes.values())
    return int(status != pytest.ExitCode.OK or not all_passed)


if __name__ == "__main__":
    raise SystemExit(main())
