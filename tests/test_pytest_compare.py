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
        assert obj["invocation_id"] in md and f"Exit {p.returncode}." in md
        assert f"| {obj['gate']['status']} | {obj['operational']['status']} | saved |" in md
        if obj["operational"]["status"] == "failed":
            assert "incomplete" in md.splitlines()[0].lower()
    return obj


needs_runner = pytest.mark.skipif(
    sandbox.backend_name() not in ("seatbelt", "bwrap"), reason="requires comparison sandbox"
)


def test_recorded_receipt_matches_public_result():
    from harness.pytest_compare import readable

    result = json.loads((EXAMPLE / "valid.json").read_text())
    # This public receipt records the original 1.6.0 run.
    assert result["producer"] == "1.6.0"
    invalid = json.loads((EXAMPLE / "invalid.json").read_text())
    assert invalid == {**result, "receipt_persisted": False}
    md = readable(result)
    assert result["invocation_id"] in md and result["nonce"] not in md
    assert "| check-1 | Target | Candidate | Assertion failed twice | Passed twice |" in md
    assert "| check-2 | Guard | Candidate | Passed twice | Passed twice |" in md
    assert md == (EXAMPLE / "receipt.md").read_text()


@needs_runner
def test_demo_prints_the_delivered_receipt(tmp_path):
    report = tmp_path / "cafe"
    proc = subprocess.run(
        [sys.executable, EXAMPLE / "demo.py", "--report-dir", report],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=scrubbed_env(),
        timeout=90,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    record = json.loads((report / "receipt.json").read_text())
    SCHEMA.validate(record)
    assert record["exit_code"] == proc.returncode
    assert record["invocation_id"] in proc.stdout and str(tmp_path) not in proc.stdout
    assert proc.stdout.strip() == (report / "receipt.md").read_text().strip()


@pytest.mark.parametrize("rejected", [False, True])
def test_failed_delivery_headline_does_not_signal_success(rejected):
    from harness.pytest_compare import _decide, readable

    result = json.loads((EXAMPLE / "valid.json").read_text())
    if rejected:
        guard = result["checks"][1]
        guard["candidate"] = result["checks"][0]["base"]
        guard["reason"] = "regression"
    _decide(result, ["publication_failed"], False)
    md = readable(result)
    title = md.splitlines()[0].lower()
    assert "incomplete" in title and ("rejected" in title) == rejected
    assert f"| {result['gate']['status']} | failed | not saved |" in md
    assert f"Exit {1 if rejected else 2}." in md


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
        ("def pytest_sessionfinish(session): session.exitstatus = 143", 143, "custom_exit"),
        ("import os\ndef pytest_runtest_call(): os._exit(143)", 143, "missing_report"),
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
    if native is None:
        assert not obj["checks"][0]["candidate"]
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
    assert "--python" in (visible_project / "out/receipt.md").read_text()


def test_first_run_unlaunchable_python_has_no_native_exit(tmp_path):
    from harness.compare_runner import _WAIT, _child_status

    proc = subprocess.run(
        [sys.executable, "-I", "-S", "-c", _WAIT, "challenge", tmp_path / "absent"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert _child_status(proc.stderr, "challenge", 2) == "launch_failed"
    assert _child_status(proc.stderr, "other", 2) is None
    assert _child_status(proc.stderr, "challenge", 0) is None
    assert _child_status("HARNESSIE_WAIT challenge 2", "challenge", 2) == 2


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


@pytest.mark.parametrize(
    "edit,reason",
    [
        ("weaken", "test_changed"),
        ("delete", "test_missing_or_ignored"),
        ("remove_function", "test_changed"),
    ],
)
def test_d06_changed_test(tmp_path, edit, reason):
    root = project(tmp_path)
    test = root / "tests/test_slug.py"
    git(root, "add", "tests/test_slug.py")
    git(root, "commit", "-qm", "Reviewed original test")
    if edit == "delete":
        test.unlink()
    elif edit == "weaken":
        test.write_text(CHECK.replace("== 'cafe'", "is not None"))
    else:
        test.write_text(CHECK.replace("test_accents", "removed"))
    obj = invoke(root)
    assert obj["exit_code"] == 2 and obj["operational"]["errors"] == [reason]
    assert obj["checks"] == [] and not obj["receipt_persisted"]
    assert obj["next_action"] == "check_selection"


@needs_runner
@pytest.mark.parametrize(
    "action,reason,phase",
    [
        ("pytest.skip('CANARY_skip')", "skipped", "call"),
        ("pytest.xfail('CANARY_expected')", "expected_failure", "call"),
        ("return", "assertion_not_reached", "call"),
    ],
)
def test_d06_candidate_bypasses_assertion(tmp_path, action, reason, phase):
    root = project(tmp_path, BAD, "def slug(s): return 'still wrong'\n")
    test = root / "tests/test_slug.py"
    test.write_text(
        CHECK.replace(
            "    print('CANARY_log')",
            f"    import pytest\n    if slug.slug('Café') == 'still wrong':\n        {action}",
        )
    )
    obj = invoke(root)
    assert obj["exit_code"] == 2 and obj["gate"]["status"] == "inconclusive"
    row = obj["checks"][0]
    assert row["base"][0]["outcome"] == "assertion"
    candidate = row["candidate"][0]
    assert candidate["native_exit"] == 0 and candidate["phase"] == phase
    assert candidate["reason"] == reason and reason in obj["operational"]["errors"]
    assert len(row["candidate"]) == len(row["base"]) == 1


@needs_runner
@pytest.mark.parametrize(
    "marker,reason",
    [
        ("skip(reason='CANARY_marker')", "skipped"),
        ("xfail(reason='CANARY_marker')", "unexpected_pass"),
        ("xfail(strict=True, reason='CANARY_marker')", "unexpected_pass"),
    ],
)
def test_d06_marker(tmp_path, marker, reason):
    root = project(tmp_path)
    test = root / "tests/test_slug.py"
    test.write_text(
        "import pytest\n"
        + CHECK.replace("def test_accents", f"@pytest.mark.{marker}\ndef test_accents")
    )
    obj = invoke(root)
    assert obj["exit_code"] == 2
    row = obj["checks"][0]
    assert row["candidate"][0]["reason"] == reason
    assert row["base"][0]["outcome"] == row["candidate"][0]["outcome"] == "unknown"


@needs_runner
def test_d06_deselection(tmp_path):
    root = project(tmp_path)
    shared_hook(
        root,
        """def pytest_collection_modifyitems(config, items):
    config.hook.pytest_deselected(items=items[:])
    items.clear()
""",
    )
    obj = invoke(root)
    assert obj["exit_code"] == 2 and obj["operational"]["errors"] == ["deselected"]
    assert obj["checks"][0]["candidate"][0]["native_exit"] == 5


@needs_runner
def test_d06_skipped_guard_is_not_retried(tmp_path):
    root = project(tmp_path)
    test = root / "tests/test_slug.py"
    test.write_text(
        CHECK + "\ndef test_optional():\n    import pytest\n    pytest.skip('CANARY_guard')\n"
    )
    obj = invoke(root, "--guard", "tests/test_slug.py::test_optional")
    assert obj["exit_code"] == 2 and obj["checks"][0]["reason"] == "transition"
    guard = obj["checks"][1]
    assert guard["reason"] == "incomplete"
    assert len(guard["base"]) == len(guard["candidate"]) == 1
    assert "skipped" in obj["operational"]["errors"]


def proof_runs(tmp_path):
    return json.loads((tmp_path / "out/private/evidence.json").read_text())["runs"]


@needs_runner
@pytest.mark.parametrize("limit", ["timeout", "truncated"])
def test_d11_stop_at_limit(tmp_path, limit):
    root = project(tmp_path)
    # A real per-process deadline shortened only inside this test launcher.
    launcher = """
from harness import compare_runner
from harness.cli import main
run = compare_runner._run_bounded
def short(*args,**kwargs):
    kwargs["timeout"]=2
    return run(*args,**kwargs)
compare_runner._run_bounded=short
raise SystemExit(main())
"""
    test = root / "tests/test_slug.py"
    code = "import time; time.sleep(8)" if limit == "timeout" else "print('x'*60000)"
    test.write_text(CHECK.replace("print('CANARY_log')", code))
    obj = invoke(root, launcher=launcher)
    assert obj["exit_code"] == 2 and obj["operational"]["errors"] == [limit]
    assert obj["next_action"] == "review_limits"
    row = obj["checks"][0]
    assert len(row["base"]) == 1 and not row["candidate"]
    runs = proof_runs(tmp_path)
    assert len(runs) == 1 and not Path(runs[0]["workspace"]).exists()
    assert row["base"][0]["reason"] == limit
    if limit == "timeout":
        assert row["base"][0]["signal"] == 9
    else:
        assert len(runs[0]["stdout"].encode()) <= 50000


@needs_runner
def test_d11_cancel_active_child(tmp_path):
    root = project(tmp_path)
    launcher = """
from harness import verify
from harness.cli import main
import os,signal
def cancel(proc):
    global child
    child=proc
    os.kill(os.getpid(),signal.SIGINT)
verify._exited_unreaped=cancel
result=main()
assert child.returncode is not None
raise SystemExit(result)
"""
    obj = invoke(root, launcher=launcher)
    assert obj["exit_code"] == 2 and obj["operational"]["errors"] == ["cancelled"]
    assert obj["next_action"] == "review_stop"
    runs = proof_runs(tmp_path)
    assert len(runs) == 1 and not Path(runs[0]["workspace"]).exists()
    assert obj["checks"][0]["base"][0]["reason"] == "cancelled"
    assert not obj["checks"][0]["candidate"]


@needs_runner
@pytest.mark.parametrize("at,new,expected", [(1, GOOD, 2), (4, GOOD, 2), (4, BAD, 1)])
def test_d11_snapshot_cleanup_failure(tmp_path, at, new, expected):
    root = project(tmp_path, BAD, new)
    # Fault injection after removing the real tree keeps the fixture self-cleaning.
    launcher = f"""
import tempfile
from pathlib import Path
from harness.cli import main
normal=tempfile.TemporaryDirectory.cleanup
count=0
def fail(self):
    global count
    normal(self)
    if Path(self.name).name.startswith("harnessie-compare-"):
        count+=1
        if count=={at}:
            raise OSError("CANARY_cleanup")
tempfile.TemporaryDirectory.cleanup=fail
raise SystemExit(main())
"""
    obj = invoke(root, launcher=launcher)
    assert obj["exit_code"] == expected and obj["receipt_persisted"]
    assert obj["operational"]["errors"] == ["cleanup_failed"]
    assert obj["next_action"] == "inspect_cleanup"
    row = obj["checks"][0]
    assert len(row["base"] + row["candidate"]) == at
    runs = proof_runs(tmp_path)
    assert len(runs) == at and "CANARY_cleanup" in runs[-1]["cleanup_error"]
    assert all(not Path(run["workspace"]).exists() for run in runs)


@needs_runner
def test_d06_guard_returns_before_its_assertion(tmp_path):
    root = project(tmp_path)
    test = root / "tests/test_slug.py"
    test.write_text(
        CHECK
        + """
def test_guard():
    if slug.slug('Café') == 'cafe':
        return
    assert slug.slug('Thé') == 'caf'
"""
    )
    obj = invoke(root, "--guard", "tests/test_slug.py::test_guard")
    target, guard = obj["checks"]
    assert obj["exit_code"] == 2 and target["reason"] == "transition"
    assert guard["candidate"][0]["reason"] == "assertion_not_reached"
    assert len(guard["candidate"]) == 1


@needs_runner
def test_d06_trace_conflict(tmp_path):
    root = project(tmp_path)
    shared_hook(
        root,
        """import sys
def pytest_runtest_call():
    sys.settrace(lambda *args: None)
""",
    )
    obj = invoke(root)
    assert obj["exit_code"] == 2 and "trace_unavailable" in obj["operational"]["errors"]


@needs_runner
def test_d06_guard_skipped_but_target_rejected(tmp_path):
    root = project(tmp_path, BAD, BAD)
    test = root / "tests/test_slug.py"
    test.write_text(
        CHECK + "\ndef test_guard():\n    import pytest\n    pytest.skip('CANARY_skip')\n"
    )
    obj = invoke(root, "--guard", "tests/test_slug.py::test_guard")
    assert obj["exit_code"] == 1 and obj["operational"]["status"] == "failed"
    assert obj["checks"][0]["reason"] == "existing_failure"
    assert len(obj["checks"][1]["base"]) == 1 and len(obj["checks"][1]["candidate"]) == 1


@needs_runner
@pytest.mark.parametrize("new,expected", [(GOOD, 2), (BAD, 1)])
def test_d11_cancel_receipt_publication(tmp_path, new, expected):
    root = project(tmp_path, BAD, new)
    launcher = """
from pathlib import Path
from harness.cli import main
def interrupt(self,dest):
    raise KeyboardInterrupt
Path.rename=interrupt
raise SystemExit(main())
"""
    obj = invoke(root, launcher=launcher)
    assert obj["exit_code"] == expected and not obj["receipt_persisted"]
    assert obj["operational"]["errors"] == ["cancelled", "publication_failed"]
    assert not (tmp_path / "out").exists() and not list(tmp_path.glob(".compare-*"))


@needs_runner
def test_d11_candidate_output_limit_after_baseline(tmp_path):
    root = project(tmp_path)
    test = root / "tests/test_slug.py"
    test.write_text(
        CHECK.replace(
            "    print('CANARY_log')",
            "    import sys\n    if slug.slug('Café') == 'cafe':\n        sys.stderr.write('x'*50001)",
        )
    )
    obj = invoke(root)
    row = obj["checks"][0]
    assert obj["exit_code"] == 2 and obj["gate"]["status"] == "inconclusive"
    assert row["candidate"][0]["native_exit"] == 0 and row["candidate"][0]["reason"] == "truncated"
    runs = proof_runs(tmp_path)
    assert len(runs) == 2 and runs[-1]["stderr_over"] and not runs[-1]["stdout_over"]


@needs_runner
@pytest.mark.parametrize(
    "name,content",
    [
        ("setup.cfg", "[metadata]\nname = cafe\n"),
        ("tox.ini", "[tox]\nenvlist = py311\n[testenv]\ncommands = pytest\n"),
        ("pytest.ini", "[pytest]\ntestpaths = tests\n"),
        ("pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'),
        (None, '"""Regression for article slugs."""\n'),
    ],
)
def test_first_run_compatible_inputs(tmp_path, name, content):
    root = project(tmp_path)
    if name:
        (root / name).write_text(content)
        git(root, "add", name)
        git(root, "commit", "-qm", "Fixed project metadata")
    else:
        (root / "tests/test_slug.py").write_text(content + CHECK)
    obj = invoke(root)
    assert obj["exit_code"] == 0 and obj["gate"]["status"] == "demonstrated"
    assert all(run["report"]["configuration"][0]["args"] == [NODE] for run in proof_runs(tmp_path))


@pytest.mark.parametrize(
    "name,content,reason",
    [
        ("setup.cfg", "[tool:pytest]\naddopts = -k other\n", "custom_discovery"),
        ("tox.ini", "[pytest]\npythonpath = src\n", "custom_discovery"),
        ("pytest.ini", "[pytest]\ntestpaths = tests\naddopts = -q\n", "custom_discovery"),
        ("pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-q"\n', "custom_discovery"),
        ("pyproject.toml", "[tool.pytest\n", "invalid_configuration"),
        ("pytest.ini", "[pytest]\nunknown = 1\n", "custom_discovery"),
        ("setup.cfg", "[metadata]\nname = cafe\n", "configuration_changed"),
        ("scripts/lint.sh", "#!/bin/sh\nexit 0\n", "unsupported_entry"),
    ],
)
def test_first_run_refusals(tmp_path, name, content, reason):
    root = project(tmp_path)
    path = root / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(content)
    if name.endswith(".sh"):
        path.chmod(0o755)
    git(root, "add", name)
    git(root, "commit", "-qm", "Policy fixture")
    if reason == "configuration_changed":
        path.write_text(content + "version = 2\n")
    obj = invoke(root)
    assert obj["operational"]["errors"] == [reason]
    assert obj["exit_code"] == 2 and not obj["checks"] and not obj["receipt_persisted"]


def test_first_run_no_interpreter_has_private_recovery(tmp_path):
    root = project(tmp_path)
    p = subprocess.run(
        [
            sys.executable,
            "-m",
            "harness.cli",
            "--root",
            root,
            "compare",
            "--base",
            "HEAD",
            "--json",
            "--python",
            tmp_path / "CANARY_missing",
            "--",
            "pytest",
            NODE,
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert p.returncode == 2
    assert json.loads(p.stdout)["operational"]["errors"] == ["check_interpreter"]
    assert "--python" in p.stderr and "CANARY" not in p.stdout + p.stderr


@needs_runner
def test_posix_cafe_consumer(tmp_path):
    out = tmp_path / "private output"
    args = ["sh", EXAMPLE / "check-cafe.sh", out, sys.executable]
    result = subprocess.run(
        args, cwd=ROOT, text=True, capture_output=True, check=False, timeout=90, env=scrubbed_env()
    )
    assert result.returncode == 0, result.stderr
    record = json.loads((out / "terminal.json").read_text())
    assert record["nonce"] != "cafe-example-v1"
    assert record == json.loads((out / "report/receipt.json").read_text())
    # A caller cannot reuse the previous output even when it is an exact match.
    assert subprocess.run(args, cwd=ROOT, capture_output=True, check=False).returncode != 0


def test_isolated_cafe_reader(tmp_path):
    import shutil

    for name in ("valid.json", "read_cafe.py"):
        shutil.copyfile(EXAMPLE / name, tmp_path / name)
    good = (tmp_path / "valid.json").read_bytes()
    receipt = tmp_path / "receipt.json"

    def accepts(stdout, status="0", nonce="cafe-example-v1", delivered=good, producer=None):
        producer_arg = [] if producer is None else [producer]
        receipt.write_bytes(delivered)
        result = subprocess.run(
            [sys.executable, "-I", "-S", "read_cafe.py", status, nonce, receipt, *producer_arg],
            cwd=tmp_path,
            input=stdout,
            capture_output=True,
            check=False,
            env={"PATH": "/usr/bin:/bin"},
        )
        return result.returncode == 0

    assert accepts(good)
    candidate = json.dumps({**json.loads(good), "producer": "1.7.0"}).encode()
    assert accepts(candidate, delivered=candidate, producer="1.7.0")
    assert not accepts(candidate, delivered=candidate)
    assert not accepts(candidate, delivered=candidate, producer="1.7.1")
    assert not accepts(good, producer="")
    assert not accepts(good, status="1")
    assert not accepts(good, status="2")
    assert not accepts(good, nonce="other")
    assert not accepts(good, delivered=b"{}")
    assert not accepts(good, delivered=good + good)
    for broken in (
        good + good,
        b"",
        b"help",
        b"log\n" + good,
        good.replace(b'"exit_code":', b'"exit_code": 2, "exit_code":'),
        good.replace(b'"exit_code": 0', b'"exit_code": false'),
        good.replace(b'"receipt_persisted": true', b'"receipt_persisted": 1'),
        json.dumps({**json.loads(good), "finished": "2026-02-31T00:00:00+00:00"}).encode(),
        json.dumps({**json.loads(good), "producer": "0.0.0"}).encode(),
    ):
        assert not accepts(broken, delivered=broken)
