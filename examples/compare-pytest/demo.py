"""Create and remove a tiny Git fixture. Run from the Harnessie source root."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ORIGINAL = """def slug(title):
    return '-'.join(title.encode('ascii', 'ignore').decode().lower().split())
"""
CANDIDATE = """import unicodedata

def slug(title):
    folded = unicodedata.normalize('NFKD', title).encode('ascii', 'ignore')
    return '-'.join(folded.decode().lower().split())
"""
TESTS = """from slug import slug

def test_accents():
    assert slug('Café au lait') == 'cafe-au-lait'

def test_formatting():
    assert slug('  Black   Coffee ') == 'black-coffee'
"""


def main():
    env = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve() / "coffee"
        (root / "src").mkdir(parents=True)
        (root / "tests").mkdir()
        source = root / "src/slug.py"
        source.write_text(ORIGINAL)
        for args in (["init", "-q"], ["add", "src/slug.py"], ["commit", "-qm", "Original"]):
            subprocess.run(
                ["git", "-c", "user.name=Example", "-c", "user.email=demo@example.invalid", *args],
                cwd=root,
                check=True,
                env=env,
            )
        source.write_text(CANDIDATE)
        (root / "tests/test_slug.py").write_text(TESTS, encoding="utf-8")
        return subprocess.call(
            [
                sys.executable,
                "-m",
                "harness.cli",
                "--root",
                str(root),
                "compare",
                "--base",
                "HEAD",
                "--guard",
                "tests/test_slug.py::test_formatting",
                *sys.argv[1:],
                "--",
                "pytest",
                "tests/test_slug.py::test_accents",
            ]
        )


if __name__ == "__main__":
    sys.exit(main())
