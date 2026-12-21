# First trial: checks-only verification

A reproducible worked example of `harnessie verify --no-verifier` against a small artifact. It makes no model calls and denies the check network access. It is a deterministic example, not an external adoption receipt or an independent model review.

To try the same fix with a third claim about the blog router, see [Add a local model verifier](../../docs/GUIDE.md#add-a-local-model-verifier). The first two steps run offline. The last step explicitly calls a local model.

For a pull request, [Gate pull requests with Harnessie Verify](../../docs/GUIDE.md#gate-pull-requests-with-harnessie-verify) uses the two testable claims and compares strict and advisory behavior. The [workflow template](verify-action/verify.yml) starts with a mock verifier.

## Files

- `claims.md`: the reviewed acceptance criteria (two claims).
- `workspace/slug.py`: a defective `slugify` that keeps punctuation.
- `workspace/test_slug.py`: the check. It exercises both claims with the standard library's `unittest`.
- `fix/slug.py`: the corrected `slugify`.

## Run it

Requirements: Python 3.11+, released Harnessie installed (`pip install harnessie`, or `pipx install harnessie`), and a usable sandbox (macOS Seatbelt, or bubblewrap, firejail or docker on Linux). An unusable sandbox is a refusal, never a skipped success.

Copy the workspace somewhere disposable so the repository stays untouched and the report lands outside the inspected workspace:

Literal
```bash
T="$(mktemp -d)" && cp -R examples/verify-first-trial/. "$T" && cd "$T"
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/claims.md" \
  --check "python3 -m unittest -q test_slug" --report-dir "$PWD/reports/1-defect" --no-verifier
echo "exit=$?"    # 1: the check executed and failed
cp fix/slug.py workspace/slug.py
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/claims.md" \
  --check "python3 -m unittest -q test_slug" --report-dir "$PWD/reports/2-corrected" --no-verifier
echo "exit=$?"    # 0: the unchanged check passed
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/claims.md" \
  --report-dir "$PWD/reports/3-no-check" --no-verifier
echo "exit=$?"    # 2: checks-only with no check verifies nothing
```

Each run writes `report.md`, `events.jsonl` and `proofs/` (the captured check output) under its `--report-dir`.

## Recorded result

Recorded 2026-11-25 with Harnessie 1.5.1 installed from PyPI by `pipx` into an isolated environment, on macOS (Seatbelt), Python 3.15, using the commands above. Each report is an excerpt: the `generated`, `workspace`, `criteria`, `inward manifest sha256` and `tool set sha256` header lines are left out, and absolute paths are shortened to `.../`. Everything shown is otherwise exactly as written. `criteria_sha256` matches `claims.md` in this directory. The 1.5.0 recording of 2026-11-18 returned the same verdicts, exit codes, criteria hash and assertion line.

Terminal output of the three runs:

```
FAILED: .../reports/1-defect/report.md
exit=1
VERIFIED: .../reports/2-corrected/report.md
exit=0
CANNOT VERIFY: .../reports/3-no-check/report.md
exit=2
```

Defect run, exit 1:

```
# Verification report: FAILED

- criteria_sha256: b0cd649f830fb73ff86bb8a3cc7584992f9ec305fe46283b7a48e4dc4d13618d
- verifier model: (none — deterministic checks only)
- harness: harnessie 1.5.1
- checks network: denied
- exit code: 1 (0 verified / 1 failed / 2 cannot verify, fail closed)

## Deterministic checks

### [FAIL] check-1

======================================================================
FAIL: test_punctuation_removed (test_slug.SlugTest.test_punctuation_removed)
----------------------------------------------------------------------
Traceback (most recent call last):
  File ".../workspace/test_slug.py", line 9, in test_punctuation_removed
    self.assertEqual(slugify("Ready, set: go!"), "ready-set-go")
    ~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError: 'ready,-set:-go!' != 'ready-set-go'
- ready,-set:-go!
?      -    -   -
+ ready-set-go


----------------------------------------------------------------------
Ran 2 tests in 0.001s

FAILED (failures=1)

## Verifier judgment

(not consulted: deterministic checks already failed: check-1)
```

Corrected run with the same criteria and check, exit 0:

```
# Verification report: VERIFIED

- criteria_sha256: b0cd649f830fb73ff86bb8a3cc7584992f9ec305fe46283b7a48e4dc4d13618d
- verifier model: (none — deterministic checks only)
- harness: harnessie 1.5.1
- checks network: denied
- exit code: 0 (0 verified / 1 failed / 2 cannot verify, fail closed)

## Deterministic checks

### [PASS] check-1

----------------------------------------------------------------------
Ran 2 tests in 0.000s

OK

## Verifier judgment

(skipped by --no-verifier; verdict rests on the checks above)
```

No check supplied, exit 2:

```
# Verification report: CANNOT VERIFY

- criteria_sha256: b0cd649f830fb73ff86bb8a3cc7584992f9ec305fe46283b7a48e4dc4d13618d
- verifier model: (none — deterministic checks only)
- harness: harnessie 1.5.1
- checks network: denied
- exit code: 2 (0 verified / 1 failed / 2 cannot verify, fail closed)

## Deterministic checks

(none supplied)

## Verifier judgment

(--no-verifier with no checks supplied: nothing was verified, failing closed)
```

## Going further: a green check beside an untested claim

`untested-claim/` holds a third claim (accented letters become plain letters), a test for it, and a fix. Run without the new test, the original check still returns `VERIFIED`: the verdict covers what the checks exercise, and nothing tested the new claim. With the test added, the check fails until the fix lands. [docs/tutorial.md](../../docs/tutorial.md) walks through all six runs, and [tutorial-run-2026-11-25.md](tutorial-run-2026-11-25.md) is their recorded transcript.

## What the verdict does and does not mean

With `--no-verifier`, Harnessie reads and fingerprints the criteria but does not interpret or verify each written claim. The verdict rests only on the supplied checks. Here the check happens to exercise both claims; in general a green check can coexist with claims nothing tested. Model-backed verification (drop `--no-verifier` and configure a verifier endpoint) is a separate step with its own requirements; see [docs/GUIDE.md](../../docs/GUIDE.md).
