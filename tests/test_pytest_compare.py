"""Draft 5 controls. Every Git fixture is a new, disposable project."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from harness import sandbox
from harness.tools.builtin import scrubbed_env

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/compare-pytest"
SCHEMA = Draft202012Validator(json.loads((EXAMPLE / "result.schema.json").read_text()))
NODE = "tests/test_slug.py::test_accents"
BAD = "def slug(s): return 'caf'\n"
GOOD = "def slug(s): return 'cafe' if s == 'Café' else 'wrong'\n"
CHECK = """import slug, os, pathlib
def test_accents():
    print('CANARY_log')
    assert not pathlib.Path('unrelated.py').exists()
    assert 'PYTEST_ADDOPTS' not in os.environ
    for var in ('TMPDIR', 'HOME', 'XDG_CACHE_HOME'):
        (pathlib.Path(os.environ[var]) / 'marker').touch(exist_ok=False)
    assert slug.slug('Café') == 'cafe'

def test_second():
    assert slug.slug('Thé') == 'the'
"""


def git(root, *args):
    return subprocess.check_output(
        [
            "git",
            "-c",
            "maintenance.auto=false",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.invalid",
            *args,
        ],
        cwd=root,
        env=scrubbed_env(),
    )


def project(tmp_path, old=BAD, new=GOOD, src="src/"):
    root = tmp_path / "CANARY_root"
    root.mkdir()
    (root / "tests").mkdir()
    file = root / (src + "slug.py")
    file.parent.mkdir(exist_ok=True)
    file.write_text(old)
    (root / ".gitignore").write_text(".env\n")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "fixture")
    file.write_text(BAD)
    git(root, "add", src + "slug.py")
    file.write_text(new)
    (root / "tests/test_slug.py").write_text(CHECK)
    (root / "unrelated.py").write_text("CANARY_untracked")
    (root / ".env").write_text("CANARY_secret")
    return root


def invoke(root, *args, report=None, launcher=None):
    report = report or root.parent / "out"
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    entry = ["-c", launcher] if launcher else ["-m", "harness.cli"]
    p = subprocess.run(
        [
            sys.executable,
            *entry,
            "--root",
            str(root),
            "compare",
            "--base",
            "HEAD",
            "--report-dir",
            str(report),
            "--json",
            *args,
            "--",
            "pytest",
            NODE,
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        env=dict(scrubbed_env(), PYTEST_ADDOPTS="-x -k nope"),
    )
    assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert p.stdout, p.stderr
    obj = json.loads(p.stdout)
    SCHEMA.validate(obj)
    assert p.returncode == obj["exit_code"]
    assert "CANARY" not in p.stdout
    if obj["receipt_persisted"]:
        assert obj == json.loads((report / "receipt.json").read_text())
        md = (report / "receipt.md").read_text()
        assert "CANARY" not in md and "unassessed" in md and obj["next_action"] in md
    return obj


needs_runner = pytest.mark.skipif(
    sandbox.backend_name() not in ("seatbelt", "bwrap"), reason="requires comparison sandbox"
)


@needs_runner
@pytest.mark.parametrize(
    "old,new,code,reason,count",
    [
        (BAD, GOOD, 0, "transition", 2),
        (GOOD, GOOD, 2, "already_passed", 1),
        (BAD, BAD, 1, "existing_failure", 2),
        (GOOD, BAD, 1, "regression", 2),
        ("raise RuntimeError('CANARY_error')", GOOD, 2, "incomplete", 1),
    ],
)
def test_d04_d05_d09_d10_d15(tmp_path, old, new, code, reason, count):
    root = project(tmp_path, old, new)
    obj = invoke(root, "--nonce", "fresh")
    assert obj["exit_code"] == code and obj["nonce"] == "fresh"
    assert obj["gate"]["generalization"] == "unassessed"
    test = obj["checks"][0]
    assert test["reason"] == reason
    assert len(test["base"]) == len(test["candidate"]) == count
    proof = json.loads((tmp_path / "out/private/evidence.json").read_text())
    assert "CANARY_log" in str(proof)
    if not code:
        assert len({x["workspace"] for x in proof["runs"]}) == 4
        assert all(x["import_in_snapshot"] for x in test["base"] + test["candidate"])
        assert [x["native_exit"] for x in test["base"]] == [1, 1]
        assert [x["native_exit"] for x in test["candidate"]] == [0, 0]
        assert [x["side"] for x in proof["runs"]] == ["base", "candidate", "candidate", "base"]
        assert (
            invoke(root, "--guard", "tests/test_slug.py::test_second", report=tmp_path / "guard")[
                "exit_code"
            ]
            == 1
        )


@pytest.fixture
def visible_project(tmp_path):
    # Bubblewrap replaces /tmp. External editable imports must remain visible
    # read-only, so the wrong-origin control actually exercises that boundary.
    if sandbox.backend_name() == "bwrap":
        with tempfile.TemporaryDirectory(dir=Path.home()) as folder:
            yield Path(folder)
    else:
        yield tmp_path


@needs_runner
def test_d07_external_import(visible_project):
    tmp_path = visible_project
    root = project(tmp_path, src="")
    (root / "tests/test_slug.py").write_text(
        f"import sys\nsys.path.insert(0, {str(root)!r})\n" + CHECK
    )
    git(root, "add", "tests/test_slug.py")
    git(root, "commit", "-qm", "shared import control")
    obj = invoke(root)
    assert obj["exit_code"] == 2
    assert obj["checks"][0]["base"][0]["import_in_snapshot"] is False
    assert "wrong_import" in obj["operational"]["errors"]


def test_d09_overlap_and_link(tmp_path):
    root = project(tmp_path)
    assert invoke(root, report=root / "out")["exit_code"] == 2
    f = root / "src/slug.py"
    f.unlink()
    f.symlink_to(root / ".env")
    obj = invoke(root)
    assert obj["exit_code"] == 2 and not obj["checks"]


@needs_runner
def test_d08_independent_and_same_process(tmp_path):
    root = project(tmp_path, GOOD, BAD)
    test = root / "tests/test_slug.py"
    test.write_text(CHECK + "\ndef test_blocked():\n    raise RuntimeError('CANARY_error')\n")
    obj = invoke(root, "--guard", "tests/test_slug.py::test_blocked")
    assert obj["exit_code"] == 1 and obj["operational"]["status"] == "failed"
    test.write_text(
        CHECK
        + "\nimport pytest\n@pytest.fixture(autouse=True)\ndef cleanup():\n    yield\n    raise RuntimeError('CANARY_error')\n"
    )
    git(root, "add", "tests/test_slug.py")
    git(root, "commit", "-qm", "shared fixture")
    obj = invoke(root, report=tmp_path / "teardown")
    assert obj["exit_code"] == 2 and obj["checks"][0]["candidate"][0]["phase"] == "teardown"


@pytest.mark.parametrize("side", ["base", "candidate"])
def test_d05_unstable(side):
    from harness.pytest_compare import classify

    passed = {"outcome": "passed", "assertion": None}
    failed = {"outcome": "assertion", "assertion": "a"}
    row = {"role": "target", "base": [failed, failed], "candidate": [passed, passed]}
    row[side][1] = passed if side == "base" else failed
    assert classify(row) == "unstable"


@needs_runner
@pytest.mark.parametrize("new,code", [(GOOD, 2), (BAD, 1)])
def test_d08_failed_publication(tmp_path, new, code):
    root = project(tmp_path, BAD, new)
    out = tmp_path / "out"
    out.mkdir()
    (out / "receipt.json").write_text("stale")
    obj = invoke(root)
    assert obj["exit_code"] == code and not obj["receipt_persisted"]
    assert "publication_failed" in obj["operational"]["errors"]
    assert (
        list(out.iterdir()) == [out / "receipt.json"]
        and (out / "receipt.json").read_text() == "stale"
    )


@needs_runner
def test_d07_editable_install(visible_project):
    tmp_path = visible_project
    import site
    import venv

    root = project(tmp_path)
    env = tmp_path / "venv"
    venv.EnvBuilder(symlinks=True).create(env)
    python = env / "bin/python"
    packages = next(env.glob("lib/python*/site-packages"))
    # Offline editable .pth mapping, using the host's installed pytest distribution.
    (packages / "project.pth").write_text(
        "\n".join([str(root / "src"), *site.getsitepackages()]) + "\n"
    )
    actual = subprocess.check_output(
        [python, "-I", "-B", "-c", "import slug; print(slug.__file__)"], cwd=tmp_path, text=True
    ).strip()
    assert Path(actual).samefile(root / "src/slug.py")
    obj = invoke(root, "--python", str(python))
    assert obj["exit_code"] == 0
    runs = json.loads((tmp_path / "out/private/evidence.json").read_text())["runs"]
    assert len({x["report"]["final"]["slug"] for x in runs}) == 4
    assert all(x["report"]["final"] == x["expected"] for x in runs)


@needs_runner
@pytest.mark.parametrize("failure", ["setup", "crash"])
def test_d04_setup_and_d08_internal_error(tmp_path, failure):
    root = project(tmp_path)
    if failure == "setup":
        fixture = """import pytest, slug
@pytest.fixture(autouse=True)
def check_setup():
    if slug.slug('Café') == 'caf':
        raise RuntimeError('CANARY_setup')
"""
    else:
        fixture = """def pytest_runtest_logreport(report):
    if report.when == 'call' and report.failed:
        raise RuntimeError('CANARY_crash')
"""
        (root / "src/slug.py").write_text(BAD)
    (root / "tests/conftest.py").write_text(fixture)
    git(root, "add", "tests/conftest.py")
    git(root, "commit", "-qm", "shared setup")
    obj = invoke(root)
    assert obj["exit_code"] == 2
    row = obj["checks"][0]
    if failure == "setup":
        assert row["base"][0]["phase"] == "setup" and row["candidate"][0]["outcome"] == "passed"
    else:
        assert (
            row["candidate"][0]["native_exit"] == 3 and row["candidate"][0]["outcome"] == "unknown"
        )


@pytest.mark.parametrize("relative", ["tests/conftest.py", "pytest.ini"])
def test_omitted_configuration(tmp_path, relative):
    root = project(tmp_path)
    (root / relative).write_text("# local only")
    obj = invoke(root)
    assert obj["exit_code"] == 2 and "unreviewed_configuration" in obj["operational"]["errors"]


def test_d10_rejects_credentials_and_public_labels(tmp_path):
    root = project(tmp_path)
    assert invoke(root, "--label", "CANARY_public")["exit_code"] == 2
    (root / "src/slug.py").write_text(GOOD + "# ghp_" + "A" * 35)
    obj = invoke(root)
    assert obj["exit_code"] == 2 and "credential_detected" in obj["operational"]["errors"]


@needs_runner
def test_d07_untracked_editable_sibling(visible_project):
    tmp_path = visible_project
    root = project(tmp_path)
    (root / "tests/conftest.py").write_text(f"import sys\nsys.path.append({str(root)!r})\n")
    git(root, "add", "tests/conftest.py")
    git(root, "commit", "-qm", "shared paths")
    (root / "unrelated.py").write_text("CANARY_untracked = True")
    (root / "tests/test_slug.py").write_text("import unrelated\n" + CHECK)
    obj = invoke(root)
    assert obj["exit_code"] == 2 and "wrong_import" in obj["operational"]["errors"]


@pytest.mark.parametrize("side", ["base", "candidate"])
@needs_runner
def test_d05_real_repeat(visible_project, side):
    tmp_path = visible_project
    root = project(tmp_path)
    # A local test-only launcher supplies a changing external clock without
    # granting sandboxed tests write access to a shared file.
    tick = tmp_path / "tick"
    original = "assert slug.slug('Café') == 'cafe'"
    cond = f"pathlib.Path({str(tick)!r}).exists()"
    changed = (
        f"assert {cond} or slug.slug('Café') == 'cafe'"
        if side == "base"
        else f"assert not {cond} and slug.slug('Café') == 'cafe'"
    )
    (root / "tests/test_slug.py").write_text(CHECK.replace(original, changed))
    launcher = f"""
from harness import pytest_compare as pc
from harness.cli import main
from pathlib import Path
original=pc.attempt
def clock(*args):
    if args[-1]["side"]=={side!r}:
        result=original(*args)
        Path({str(tick)!r}).touch()
        return result
    return original(*args)
pc.attempt=clock
raise SystemExit(main())
"""
    obj = invoke(root, launcher=launcher)
    assert obj["exit_code"] == 2 and obj["checks"][0]["reason"] == "unstable"
    assert all(len(obj["checks"][0][k]) == 2 for k in ("base", "candidate"))


@needs_runner
@pytest.mark.parametrize("new,code", [(GOOD, 2), (BAD, 1)])
def test_d08_atomic_failure(tmp_path, new, code):
    root = project(tmp_path, BAD, new)
    launcher = """
from pathlib import Path
from harness.cli import main
def fail(self,dest):
    assert (self/'receipt.md').exists() and (self/'receipt.json').exists()
    raise OSError("CANARY_interruption")
Path.rename=fail
raise SystemExit(main())
"""
    obj = invoke(root, launcher=launcher)
    assert obj["exit_code"] == code and not obj["receipt_persisted"]
    assert "publication_failed" in obj["operational"]["errors"]
    assert not (tmp_path / "out").exists() and not list(tmp_path.glob(".compare-*"))


def test_portable_schema():
    SCHEMA.check_schema(SCHEMA.schema)
    assert SCHEMA.is_valid(json.loads((EXAMPLE / "valid.json").read_text()))
    assert not SCHEMA.is_valid(json.loads((EXAMPLE / "invalid.json").read_text()))


@needs_runner
def test_committed_candidate_flat_layout(tmp_path):
    root = project(tmp_path, src="")
    git(root, "add", "slug.py", "tests/test_slug.py")
    git(root, "commit", "-qm", "candidate")
    (root / "slug.py").write_text(BAD)
    # HEAD is the reviewed candidate, not the dirty bytes on disk.
    obj = invoke(root, "--base", "HEAD^", "--candidate", "HEAD")
    assert obj["exit_code"] == 0 and obj["request"]["dirty"] is False


@needs_runner
def test_d09_network_and_write_isolation(visible_project):
    root = project(visible_project)
    probe = f"""
    import socket
    import pytest
    with pytest.raises(OSError):
        pathlib.Path({str(root / "outside")!r}).touch()
    with pytest.raises(OSError):
        pathlib.Path('src/slug.py').write_text('changed')
    import sys
    if sys.platform == "darwin":
        with pytest.raises(OSError):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0))
    else:
        assert pathlib.Path("/proc/self/ns/net").readlink().name != {str(Path("/proc/self/ns/net").readlink()) if sys.platform == "linux" else None!r}
"""
    (root / "tests/test_slug.py").write_text(CHECK.replace("    print('CANARY_log')", probe))
    obj = invoke(root)
    assert obj["exit_code"] == 0
    assert not (root / "outside").exists()


def test_d09_deletions_and_drift(tmp_path):
    from harness.compare_sources import capture

    root = project(tmp_path)
    extra = root / "obsolete.py"
    extra.write_text("old = True")
    git(root, "add", "obsolete.py")
    git(root, "commit", "-qm", "deletion control")
    extra.unlink()
    inputs, trees = capture(root.resolve(), "HEAD", None, [NODE])
    assert inputs["state"]["deleted"] == ["obsolete.py"]
    assert "obsolete.py" in trees["base"] and "obsolete.py" not in trees["candidate"]
    assert trees["candidate"]["src/slug.py"] == GOOD.encode()
    launcher = """
from harness import pytest_compare as pc
from harness.cli import main
original=pc.capture
def recapture(*args):
    inputs,copies=original(*args)
    if getattr(recapture, 'again', False):
        inputs['state']['dirty']=False
    recapture.again=True
    return inputs,copies
pc.capture=recapture
raise SystemExit(main())
"""
    obj = invoke(root, launcher=launcher)
    assert obj["exit_code"] == 2 and "source_drift" in obj["operational"]["errors"]


def shared_hook(root, code):
    (root / "conftest.py").write_text(code)
    git(root, "add", "conftest.py")
    git(root, "commit", "-qm", "Same hooks on both sides")


@needs_runner
@pytest.mark.parametrize(
    "hook,native,reason",
    [
        ("def pytest_runtest_call(): raise KeyboardInterrupt()", 2, "interrupted"),
        ("def pytest_sessionstart(): raise RuntimeError('CANARY')", 3, "runner_error"),
        (
            "import pytest\ndef pytest_sessionstart(): raise pytest.UsageError('CANARY')",
            4,
            "usage_error",
        ),
        ("def pytest_collection_modifyitems(items): items.clear()", 5, "no_tests"),
        (
            "import pytest\ndef pytest_runtest_call(): pytest.exit('CANARY', returncode=17)",
            17,
            "custom_exit",
        ),
        ("def pytest_sessionfinish(session): session.exitstatus = 71", 71, "custom_exit"),
        ("def pytest_sessionfinish(session): session.exitstatus = 6", 6, "custom_exit"),
        ("def pytest_sessionfinish(session): session.exitstatus = 0", 0, "exit_mismatch"),
        (
            "import os, signal\ndef pytest_runtest_call(): os.kill(os.getpid(), signal.SIGTERM)",
            None,
            "signal",
        ),
    ],
)
def test_d02_exit_evidence(tmp_path, hook, native, reason):
    root = project(tmp_path)
    shared_hook(root, hook)
    obj = invoke(root)
    assert obj["exit_code"] == 2 and obj["operational"]["status"] == "failed"
    attempt = obj["checks"][0]["base"][0]
    assert attempt["native_exit"] == native
    assert attempt["signal"] == (15 if native is None else None)
    assert reason in (tmp_path / "out/receipt.md").read_text()
    assert attempt["outcome"] == "unknown" and attempt["reason"] == reason
    assert reason in obj["operational"]["errors"]


@needs_runner
def test_d02_warning_limit(tmp_path):
    if not hasattr(pytest.ExitCode, "MAX_WARNINGS_ERROR"):
        pytest.skip("requires pytest warning limit support")
    root = project(tmp_path)
    shared_hook(
        root,
        """import warnings
def pytest_configure(config):
    config.option.max_warnings = 0
def pytest_runtest_call():
    warnings.warn('CANARY_warning')
""",
    )
    obj = invoke(root)
    candidate = obj["checks"][0]["candidate"][0]
    assert obj["exit_code"] == 2 and candidate["native_exit"] == 6
    assert candidate["reason"] == "warning_limit"
    assert "warning_policy_changed" in obj["operational"]["errors"]


@needs_runner
def test_d02_launch_and_missing_pytest(visible_project):
    import venv

    root = project(visible_project)
    obj = invoke(root, "--python", str(visible_project / "absent"))
    assert obj["exit_code"] == 2 and not obj["checks"]
    assert obj["operational"]["errors"] == ["check_interpreter"]
    empty = visible_project / "no-pytest"
    venv.EnvBuilder(symlinks=True).create(empty)
    obj = invoke(root, "--python", str(empty / "bin/python"))
    obs = obj["checks"][0]["base"][0]
    assert obj["exit_code"] == 2 and obs["reason"] == "pytest_unavailable"
    assert obs["native_exit"] == 1 and not obj["checks"][0]["candidate"]


@needs_runner
@pytest.mark.parametrize(
    "hook,reason",
    [
        (
            """def pytest_configure(config):
    config.pluginmanager.register(object(), 'CANARY_unexpected')
""",
            "unexpected_plugin",
        ),
        (
            """def pytest_collection_modifyitems(items):
    items[0].obj = lambda: None
""",
            "discovery_override",
        ),
        (
            """def pytest_configure(config):
    config.option.importmode = 'prepend'
""",
            "discovery_override",
        ),
        (
            """def pytest_runtest_logreport(report):
    if report.when == 'call':
        report.outcome = 'passed'
""",
            "report_conflict",
        ),
    ],
)
def test_d16_interference(tmp_path, hook, reason):
    root = project(tmp_path)
    shared_hook(root, hook)
    obj = invoke(root)
    assert obj["exit_code"] == 2
    assert reason in obj["operational"]["errors"]
    assert obj["checks"][0]["base"][0]["outcome"] == "unknown"


@needs_runner
def test_d16_candidate_only_replacement(tmp_path):
    # A hook can preserve the node ID while substituting a no-op for the actual test.
    root = project(tmp_path, BAD, "def slug(s): return 'still wrong'\n")
    shared_hook(
        root,
        """import slug
def pytest_collection_modifyitems(items):
    if slug.slug('Café') == 'still wrong':
        items[0].obj = lambda: None
""",
    )
    obj = invoke(root)
    assert obj["exit_code"] == 2 and "discovery_override" in obj["operational"]["errors"]


@needs_runner
def test_d16_conflicting_process_status(tmp_path):
    root = project(tmp_path)
    launcher = """
from harness import compare_runner
from harness.cli import main
from dataclasses import replace
original = compare_runner._run_bounded
def different_status(*args, **kwargs):
    raw = original(*args, **kwargs)
    return replace(raw, returncode=1-raw.returncode)
compare_runner._run_bounded=different_status
raise SystemExit(main())
"""
    obj = invoke(root, launcher=launcher)
    assert obj["exit_code"] == 2 and obj["operational"]["errors"] == ["exit_mismatch"]
    assert obj["checks"][0]["base"][0]["native_exit"] == 0


@needs_runner
def test_d16_alternative_call_hook(tmp_path):
    root = project(tmp_path, BAD, "def slug(s): return 'still wrong'\n")
    shared_hook(
        root,
        """import slug
def pytest_pyfunc_call(pyfuncitem):
    if slug.slug('Café') == 'still wrong':
        return True
""",
    )
    obj = invoke(root)
    assert obj["exit_code"] == 2
    assert "execution_override" in obj["operational"]["errors"]


@needs_runner
@pytest.mark.parametrize(
    "change",
    [
        "record['exit'] = bool(record['exit'])",
        "record['phases'][1]['assertion'] = ['x']",
        "del record['plugins']",
        "record['configuration'][0]['root'] = 'CANARY_elsewhere'",
        "record['phases'][1]['expected'] = None",
    ],
)
def test_d16_malformed_report(tmp_path, change):
    root = project(tmp_path)
    launcher = f"""
import json
from dataclasses import replace
from harness import compare_runner
from harness.cli import main
run = compare_runner._run_bounded
def malformed(*args, **kwargs):
    proc = run(*args, **kwargs)
    if proc.returncode:
        prefix, _, frame = proc.stdout.rpartition(b'HARNESSIE_RESULT ')
        record = json.loads(frame)
        {change}
        return replace(proc, stdout=prefix + b'HARNESSIE_RESULT ' + json.dumps(record).encode())
    return proc
compare_runner._run_bounded = malformed
raise SystemExit(main())
"""
    obj = invoke(root, launcher=launcher)
    assert obj["exit_code"] == 2
    assert obj["checks"][0]["base"][0]["outcome"] == "unknown"


@needs_runner
def test_d02_empty_success_is_not_a_report(tmp_path):
    root = project(tmp_path)
    obj = invoke(root, "--python", "/usr/bin/true")
    assert obj["exit_code"] == 2
    obs = obj["checks"][0]["base"][0]
    assert obs["native_exit"] == 0 and obs["reason"] == "missing_report"
