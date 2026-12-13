# Tutorial: catch a wrong change before you accept it

An AI agent tells us a change is ready. In this tutorial we check that claim instead of trusting it: we watch a real check fail on a wrong change, fix the change, watch the same check pass, and then see the one thing a passing check doesn't prove.

## 1. What we'll have at the end

Six verification reports from one small example, and the habit of reading a verdict before accepting a change. The runs make no model calls, and the checks get no network access.

Requirements: Python 3.11 or newer, `pipx`, and a usable sandbox: Seatbelt on macOS, or bubblewrap, firejail or docker on Linux. WSL2 follows Linux; bare Windows has no supported shell sandbox. Every command below runs from one new, empty folder, in one terminal.

## 2. Install Harnessie

Installation reaches PyPI and writes only to your user environment.

Literal
```bash
pipx install harnessie
pipx list --short | grep harnessie
```

The second command prints the installed version. The transcript below used 1.5.1. A fresh install may show 1.6.0 or later and use different wording for checks-only results.

```text
harnessie 1.5.1
```

There's no separate sandbox check to run: if no usable sandbox exists, the first verification in step 5 refuses with `CANNOT VERIFY` and exit 2, rather than running the check unconfined.

## 3. Get the example

This downloads the released 1.5.1 example into the current folder: a small `slugify` function, its acceptance criteria, one check, and a fix.

Literal
```bash
mkdir harnessie-tutorial && cd harnessie-tutorial
curl -sL https://github.com/snapsynapse/harnessie/archive/refs/tags/v1.5.1.tar.gz | tar -xz --strip-components=3 harnessie-1.5.1/examples/verify-first-trial
ls
```

```text
claims.md
fix
README.md
workspace
```

## 4. Read what's claimed, and what the check exercises

Before running anything, we read the two inputs Harnessie will use: the criteria (what the change claims) and the check (what actually gets tested).

Literal
```bash
cat claims.md workspace/test_slug.py
```

```text
# Acceptance criteria

- `slugify` lowercases the title and joins words with hyphens.
- `slugify` removes punctuation.
import unittest
from slug import slugify

class SlugTest(unittest.TestCase):
    def test_spaces(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_punctuation_removed(self):
        self.assertEqual(slugify("Ready, set: go!"), "ready-set-go")

if __name__ == "__main__":
    unittest.main()
```

Two claims, and one check that runs two tests, one for each. Here, every claim has a test. Step 8 shows what happens when one doesn't.

## 5. Verify the wrong change

`workspace/slug.py` lowercases the title and joins words with hyphens, but it keeps punctuation. We verify it against the criteria, with the test as the check.

Literal
```bash
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/claims.md" \
  --check "python3 -m unittest -q test_slug" --report-dir "$PWD/reports/1-defect" --no-verifier
echo "exit=$?"
```

```text
FAILED: .../reports/1-defect/report.md
exit=1
```

`FAILED`, exit 1: the check ran and failed. The report says exactly what failed, and `proofs/` keeps the check's full output:

Literal
```bash
grep AssertionError reports/1-defect/report.md
ls reports/1-defect reports/1-defect/proofs
```

```text
AssertionError: 'ready,-set:-go!' != 'ready-set-go'
reports/1-defect:
events.jsonl
proofs
report.md

reports/1-defect/proofs:
check-check-1-attempt1.txt
trace-metrics.json
```

The punctuation is still there. That's the wrong change caught, with evidence we can point to rather than a claim we had to believe.

## 6. Fix it and verify again

We replace the function with the corrected version and run the same command against the same criteria and the same check. Only the report folder changes.

Literal
```bash
cp fix/slug.py workspace/slug.py
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/claims.md" \
  --check "python3 -m unittest -q test_slug" --report-dir "$PWD/reports/2-corrected" --no-verifier
echo "exit=$?"
grep -h criteria_sha256 reports/1-defect/report.md reports/2-corrected/report.md
```

```text
VERIFIED: .../reports/2-corrected/report.md
exit=0
- criteria_sha256: b0cd649f830fb73ff86bb8a3cc7584992f9ec305fe46283b7a48e4dc4d13618d
- criteria_sha256: b0cd649f830fb73ff86bb8a3cc7584992f9ec305fe46283b7a48e4dc4d13618d
```

`VERIFIED`, exit 0. Both reports carry the same `criteria_sha256`, so we know the criteria didn't move between the failure and the pass: the change got better, not the bar lower.

## 7. Verify with no check at all

Literal
```bash
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/claims.md" \
  --report-dir "$PWD/reports/3-no-check" --no-verifier
echo "exit=$?"
```

```text
CANNOT VERIFY: .../reports/3-no-check/report.md
exit=2
```

`CANNOT VERIFY`, exit 2. With nothing run, nothing was verified, and Harnessie says so instead of guessing. This is the fail-closed default: a pipeline that treats exit 2 as anything but a stop would accept work nobody checked.

## 8. A green check beside an untested claim

The README states the limit of checks-only mode: the verdict rests on the checks, so a passing check can sit beside a claim nothing tested. Here we watch that happen.

We add a third claim, that accented letters become plain letters, and verify with the same check as before.

Literal
```bash
mkdir -p untested-claim/fix
cat > untested-claim/claims.md <<'EOF'
# Acceptance criteria

- `slugify` lowercases the title and joins words with hyphens.
- `slugify` removes punctuation.
- `slugify` turns accented letters into plain letters: `Café au lait` becomes `cafe-au-lait`.
EOF
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/untested-claim/claims.md" \
  --check "python3 -m unittest -q test_slug" --report-dir "$PWD/reports/4-untested-claim" --no-verifier
echo "exit=$?"
grep -h criteria_sha256 reports/4-untested-claim/report.md
```

```text
VERIFIED: .../reports/4-untested-claim/report.md
exit=0
- criteria_sha256: 94125edee619ae63e8b52f0eb5251c22c9c28bd57caa3b05736789e3729c77bd
```

`VERIFIED`, exit 0, under new criteria (the hash changed). But nothing tested the new claim. The report is honest about this: it says the verdict rests on the checks above. The judgment is ours: a green verdict covers what the checks exercise, and no more.

Now we add a test for the new claim and include it in the check:

Literal
```bash
cat > untested-claim/test_accents.py <<'EOF'
import unittest
from slug import slugify

class AccentTest(unittest.TestCase):
    def test_accents_become_plain_letters(self):
        self.assertEqual(slugify("Café au lait"), "cafe-au-lait")

if __name__ == "__main__":
    unittest.main()
EOF
cp untested-claim/test_accents.py workspace/
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/untested-claim/claims.md" \
  --check "python3 -m unittest -q test_slug test_accents" --report-dir "$PWD/reports/5-tested-claim" --no-verifier
echo "exit=$?"
grep AssertionError reports/5-tested-claim/report.md
```

```text
FAILED: .../reports/5-tested-claim/report.md
exit=1
AssertionError: 'caf-au-lait' != 'cafe-au-lait'
```

`FAILED`, exit 1. The function we just saw verified drops the accented letter instead of converting it. The earlier green verdict was true about the checks and silent about this.

We fix the function so it converts accented letters first, and verify once more:

Literal
```bash
cat > untested-claim/fix/slug.py <<'EOF'
import re
import unicodedata


def slugify(title):
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    words = re.findall(r"[a-z0-9]+", plain.lower())
    return "-".join(words)
EOF
cp untested-claim/fix/slug.py workspace/slug.py
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/untested-claim/claims.md" \
  --check "python3 -m unittest -q test_slug test_accents" --report-dir "$PWD/reports/6-fixed" --no-verifier
echo "exit=$?"
```

```text
VERIFIED: .../reports/6-fixed/report.md
exit=0
```

`VERIFIED`, exit 0, and this time every claim has a test behind it.

The six runs, in order: 1, 0, 2, 0, 1, 0. The same files ship in the repository under `examples/verify-first-trial/untested-claim/`.

## 9. Your own change

Write a short Markdown criteria file for the change, and pick checks that exercise each claim: the project's test command, a linter or a build.

Replace: WORKSPACE_PATH -> absolute path to the workspace holding the change.
Replace: CLAIMS_PATH -> absolute path to your reviewed Markdown criteria file.
Replace: CHECK_COMMAND -> the check command, run from WORKSPACE_PATH, for example `python3 -m pytest -q` or `npm test`.
Replace: REPORT_PATH -> a new folder for the report, outside WORKSPACE_PATH.

Customize
```bash
harnessie verify --workspace "WORKSPACE_PATH" --criteria "CLAIMS_PATH" --check "CHECK_COMMAND" --report-dir "REPORT_PATH" --no-verifier
```

`--check` is repeatable. Before accepting a `VERIFIED`, read the criteria against the checks, as in step 8: `--no-verifier` reads and fingerprints the criteria but doesn't interpret or verify each written claim.

## 10. Where next

- Gate pull requests: [Harnessie Verify on the GitHub Marketplace](https://github.com/marketplace/actions/harnessie-verify) runs the same verdicts and exit codes in CI.
- Add a model verifier for claims a check can't reach: drop `--no-verifier` and configure a verifier endpoint, as the [user guide](GUIDE.md) describes. That sends the artifacts to the endpoint you configure.
- The full harness, with workers, ownership lanes, budgets and an audit log: [getting started](getting-started.md).
