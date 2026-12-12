# Harnessie 1.6 local comparison checks, December 12, 2026

## What changed

Starting at `f19ed1c`, only two of seven intentionally comparable synthetic projects reached a demonstrated transition. With these changes all seven did, and all nine negative cases still blocked on both systems. These are selected fixtures, not a sample of developers or repositories.

| Fixture | Before | After |
|---|---|---|
| Flat module or package under src | Both demonstrated | Both demonstrated |
| Unchanged packaging metadata in setup.cfg or a tox environment without pytest settings | Refused | Both demonstrated |
| Unchanged testpaths pointing to tests, in pytest.ini or pyproject.toml | Refused | Both demonstrated |
| New test module with a leading docstring | Refused | Demonstrated |
| Executable file, symbolic link, changed configuration, custom addopts, malformed TOML, ambiguous imports or mixed implementation and test file | Refused | All seven refused |
| Missing interpreter or unusable environment | Blocked | Both blocked with recovery instructions |

Each fresh Git project had an uncommitted change to a function and a new named assertion. One CLI process per case used pytest 9.1.1. The checks compared the actual exit to stdout, checked delivered JSON and private canaries, and compared file bytes before and after. The successful runs took 0.97 to 1.05 seconds on macOS and 0.69 to 0.73 seconds on Linux. Median times were 0.98 and 0.72 seconds. These times exclude fixture preparation, environment setup and reading the result. They do not measure the five-minute user goal.

The [source controls](../tests/test_pytest_compare.py) keep unchanged configuration, explicit node selection, private sandbox configuration, repeat requirements and import checks. An attempt to use a Python environment under Linux's private /tmp produced an exit mismatch before the fix. The supervisor now reports a launch failure without inventing a child exit. A visible interpreter missing pytest still produces `pytest_unavailable`. Neither case triggers installation or automatic interpreter selection.

## Interoperability

The [POSIX caller](../examples/compare-pytest/check-cafe.sh) saves the producer status and stdout separately. Its [standard-library reader](../examples/compare-pytest/read_cafe.py) runs without site packages. It accepts only the reviewed Café success with a fresh caller nonce and a matching delivered JSON file. It rejects duplicates, stale challenges, wrong status, invalid dates and conflicting types. A recipient must trust the reference fixture independently. The [general Node reader](../examples/compare-pytest/interpret.mjs) still handles other reviewed comparisons, including mixed outcomes.

The recorded Café result validated against the Harnessie schema and failed validation against each of three existing experimental `posix-json-v1` schemas. This was offline schema inspection. No external tool or service was run.

| Consumer contract | Exit 0 | Confirmed gate rejection | Inconclusive or incomplete |
|---|---|---|---|
| Harnessie compare with JSON | Demonstrated and saved | 1, even with an independent operational failure | 2 without surviving rejection |
| [GuideCheck verify](https://github.com/snapsynapse/guidecheck/blob/d0b6b2d508c5894d0f01470c071eca999301b6ec/docs/cli-contract.md) | Acceptance or help | 2 | 3 for a capability limit, separate operational failures |
| [A11y adapter](https://github.com/snapsynapse/skill-a11y-audit/blob/7b59c505143aa9bbea439637b87b2ed8fc75e943/a11y-audit/references/cli-contract.md) | Accepted or no gate | 2 after reporting | 3 for inconclusive, later operational failure takes precedence |
| Internal project reconciliation pilot | Accepted or other successful operations | 2 | Separate operational failures with mutation state |

All three pilots require a contract identity and terminal marker plus tool-specific fields. Harnessie uses its own schema, invocation identity, check roles, predicate and receipt state. Never translate results by integer alone. No common profile or third-party adoption is claimed.

## R6 evidence and remaining limits

- The [comparison controls](../tests/test_pytest_compare.py) cover D02, D04 through D11, D15 and D16. The [consumer controls](../tests/test_compare_consumer.py) cover D03 and D13. The [D01 record](d01-consumers-2026-12-12.md) separates the pinned Action simulation from the Harbor example. D12 and D14 remain outside this release gate.
- macOS arm64, CPython 3.13.9 and Seatbelt ran the full suite with 2,456 passes, 28 expected failures and four skips. The three optional Harbor integrations passed separately with Harbor 0.24.0 in a 59-test run. The live-provider module stayed disabled. All 76 offline evaluations passed.
- Ubuntu 24.04.4 arm64, CPython 3.12.3 and bubblewrap 0.9.0 passed all 104 comparison and consumer tests with pytest 9.1.1. The isolated guest used a temporary AppArmor profile for bubblewrap while the global restriction stayed enabled. The profile and guest were removed.
- On each OS the focused subset passed 35 tests on pytest 9.2.0 and 34 on 8.0.0. The latter lacks the native warning-limit feature. Its skipped combination remains unqualified. This is not a full release matrix.
- The same local wheel passed [fresh installation](../scripts/fresh_install_smoke.py) on both systems. The isolated installation refused missing pytest and then completed the Café example with the project interpreter. The package still uses version 1.5.1. Skipping the installed comparison without an admitted backend does not qualify that environment.
- The [replay check](../scripts/check-compare-replay.mjs) exercises recorded outcomes, three steps and reset in a simulated DOM. Browser, device, recipient and pilot acceptance remain open. No change to downstream repositories, published packages, Homebrew or hosted content is implied.

From a source checkout with development dependencies, an admitted sandbox and Node 18 or later, run the local controls.
Literal
```bash
python3 -m pytest -q -rs tests/test_pytest_compare.py tests/test_compare_consumer.py
node scripts/check-compare-replay.mjs
node examples/compare-pytest/check.mjs
node examples/compare-pytest/check-results.mjs
```
