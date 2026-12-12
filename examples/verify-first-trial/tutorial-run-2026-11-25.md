# Tutorial run, 2026-11-25

Recorded evidence for [docs/tutorial.md](../../docs/tutorial.md): its Literal blocks run in order, in one fresh `bash --noprofile --norc` shell, from an empty folder, on macOS (Seatbelt), with Harnessie 1.5.1 installed by `pipx` into an isolated `PIPX_HOME` (Python 3.15.2). The machine also had a Homebrew Harnessie, hence pipx's PATH note; `command -v harnessie` resolved to the pipx install. Absolute paths are shortened to `.../` and unittest timings to `0.000s`; nothing else is changed. A second fresh run compared every shown output with the page: no differences.

Exit codes in order: 1 0 2 0 1 0

## Block 1

```bash
pipx install harnessie
pipx list --short | grep harnessie
```

```text
creating virtual environment...
creating shared libraries...
upgrading shared libraries...
installing harnessie...
⚠️  Note: harnessie was already on your PATH at /opt/homebrew/bin/harnessie
done! ✨ 🌟 ✨
  installed package harnessie 1.5.1, installed using Python 3.15.2
  These apps are now available
    - harnessie
harnessie 1.5.1
```

## Block 2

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

## Block 3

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

## Block 4

```bash
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/claims.md" \
  --check "python3 -m unittest -q test_slug" --report-dir "$PWD/reports/1-defect" --no-verifier
echo "exit=$?"
```

```text
FAILED: .../reports/1-defect/report.md
exit=1
```

## Block 5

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

## Block 6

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

## Block 7

```bash
harnessie verify --workspace "$PWD/workspace" --criteria "$PWD/claims.md" \
  --report-dir "$PWD/reports/3-no-check" --no-verifier
echo "exit=$?"
```

```text
CANNOT VERIFY: .../reports/3-no-check/report.md
exit=2
```

## Block 8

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

## Block 9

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

## Block 10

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

