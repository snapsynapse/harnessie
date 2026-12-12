"""Read-only Git input capture for the experimental, pure-Python comparison."""

from __future__ import annotations

import ast
import configparser
import hashlib
import json
import os
import re
import stat
import subprocess
import tomllib
from pathlib import Path

from .quarantine import find_secrets
from .tools.builtin import scrubbed_env

CONFIG = {
    "conftest.py",
    "pytest.ini",
    ".pytest.ini",
    "pytest.toml",
    ".pytest.toml",
    "tox.ini",
    "setup.cfg",
    "pyproject.toml",
}
MAX_TREE = 32 * 1024 * 1024
MAX_FILES = 4096


class Refusal(ValueError):
    """Only stable, public reason IDs go in this exception."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def identity(files):
    return {name: digest(data) for name, data in sorted(files.items())}


def fingerprint(obj):
    return digest(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode())


def _git(root, *args, data=None):
    env = dict(
        scrubbed_env(),
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1",
    )
    proc = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", *args],
        cwd=root,
        input=data or b"",
        check=False,
        capture_output=True,
        env=env,
        timeout=30,
    )
    if proc.returncode:
        raise Refusal("git_input")
    return proc.stdout


def _safe(name):
    path = Path(name)
    if (
        path.is_absolute()
        or ".." in path.parts
        or path.as_posix() != name
        or any(
            part.lower()
            in (
                ".git",
                ".venv",
                "__pycache__",
                ".pytest_cache",
                ".netrc",
                ".npmrc",
                ".pypirc",
                ".ssh",
                "credentials",
                "id_rsa",
                "id_ed25519",
            )
            or part.lower().startswith(".env")
            for part in path.parts
        )
        or path.suffix.lower() in (".pem", ".key", ".p12", ".pyc", ".so", ".pyd")
        or any(ord(c) < 32 for c in name)
    ):
        raise Refusal("unsupported_path")


def _entries(raw):
    for row in raw.rstrip(b"\0").split(b"\0"):
        if not row:
            continue
        meta, name = row.decode().split("\t", 1)
        _safe(name)
        mode, second, third = meta.split()
        if mode != "100644" or third in ("1", "2", "3"):
            raise Refusal("unsupported_entry")
        yield name, second, third


def _commit(root, ref):
    oid = (
        _git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip().decode()
    )
    entries = list(_entries(_git(root, "ls-tree", "-rz", oid)))
    if len(entries) > MAX_FILES:
        raise Refusal("snapshot_limit")
    sizes = _git(
        root,
        "cat-file",
        "--batch-check=%(objectsize)",
        data=b"".join(x[2].encode() + b"\n" for x in entries),
    )
    if sum(map(int, sizes.splitlines())) > MAX_TREE:
        raise Refusal("snapshot_limit")
    raw = _git(root, "cat-file", "--batch", data=b"".join(x[2].encode() + b"\n" for x in entries))
    files, pos = {}, 0
    for name, kind, blob in entries:
        end = raw.index(b"\n", pos)
        actual, typ, size = raw[pos:end].decode().split()
        if actual != blob or kind != typ or typ != "blob":
            raise Refusal("git_input")
        pos = end + 1
        files[name] = raw[pos : pos + int(size)]
        pos += int(size) + 1
    return oid, files


def _read(root, name):
    path = root / name
    if path.resolve() != path or path.is_symlink():
        raise Refusal("unsafe_link")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o111:
        raise Refusal("unsupported_entry")
    with open(path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        if not os.path.samestat(info, os.fstat(f.fileno())):
            raise Refusal("source_drift")
        return f.read(MAX_TREE + 1)


def _working(root, selected):
    index = {name: blob for name, blob, _ in _entries(_git(root, "ls-files", "-sz"))}
    others = set(_git(root, "ls-files", "-zo", "--exclude-standard").decode().split("\0")) - {""}
    if not selected <= index.keys() | others:
        raise Refusal("test_missing_or_ignored")
    for test in selected:
        for parent in Path(test).parents:
            for config in CONFIG:
                name = str(parent / config)
                if name not in index and os.path.lexists(root / name):
                    raise Refusal("unreviewed_configuration")
    if len(index.keys() | selected) > MAX_FILES:
        raise Refusal("snapshot_limit")
    files = {}
    total = 0
    for name in sorted(index.keys() | selected):
        try:
            files[name] = _read(root, name)
            total += len(files[name])
            if total > MAX_TREE:
                raise Refusal("snapshot_limit")
        except FileNotFoundError:
            if name in selected:
                raise Refusal("test_missing_or_ignored")
    head, committed = _commit(root, "HEAD")
    staged = index != {name: blob for name, _, blob in _entries(_git(root, "ls-tree", "-rz", head))}
    return files, {
        "head": head,
        "staged": staged,
        "dirty": staged or files != committed or bool(others),
        "deleted": sorted(committed.keys() - files.keys()),
        "omitted_untracked": len(others - selected),
        "selected_untracked": sorted(selected & others),
    }


def _target(name, files, base):
    try:
        tree = ast.parse(files[name])
    except SyntaxError:
        raise Refusal("invalid_test") from None
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(x.name for x in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
            imports.update(node.module + "." + x.name for x in node.names if x.name != "*")
    modules = {}
    for mod in sorted(imports):
        rel = mod.replace(".", "/")
        paths = [
            prefix + rel + suffix
            for prefix in ("", "src/")
            for suffix in (".py", "/__init__.py")
            if prefix + rel + suffix in files or prefix + rel + suffix in base
        ]
        if not paths:
            continue
        if len(paths) != 1 or paths[0] not in files or paths[0] not in base or paths[0] == name:
            raise Refusal("ambiguous_import")
        modules[mod] = paths[0]
    if not modules:
        raise Refusal("no_project_import")
    return modules


def _check_config(name, data):
    """Allow inert metadata only. Never apply project options to the isolated runner."""
    if name == "conftest.py":
        return
    try:
        text = data.decode("utf-8")
        if name == "pyproject.toml":
            tools = tomllib.loads(text).get("tool", {})
            if not isinstance(tools, dict):
                raise Refusal("invalid_configuration")
            if "pytest" not in tools or tools["pytest"] == {
                "ini_options": {"testpaths": ["tests"]}
            }:
                return
        elif name in ("setup.cfg", "tox.ini", "pytest.ini"):
            ini = configparser.ConfigParser(interpolation=None)
            ini.read_string(text)
            if name == "pytest.ini":
                # A named node bypasses the default location for bare pytest.
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                if (
                    len(lines) == 2
                    and lines[0] == "[pytest]"
                    and re.fullmatch(r"testpaths\s*=\s*tests", lines[1])
                ):
                    return
            elif not any(
                line.lstrip().startswith("[") and "pytest" in line.lower()
                for line in text.splitlines()
            ):
                return
    except (UnicodeError, tomllib.TOMLDecodeError, configparser.Error):
        raise Refusal("invalid_configuration") from None
    raise Refusal("custom_discovery")


def capture(root, ref, candidate, nodes):
    if Path(_git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve() != root:
        raise Refusal("use_git_root")
    if len(set(nodes)) != len(nodes) or not all(
        re.fullmatch(r"(?:[\w.-]+/)*test_\w+\.py::test_\w+", n) for n in nodes
    ):
        raise Refusal("select_named_test")
    selected = {n.split("::")[0] for n in nodes}
    for name in selected:
        _safe(name)
    base_id, base = _commit(root, ref)
    if candidate:
        cid, change = _commit(root, candidate)
        state = {"head": cid, "dirty": False}
    else:
        change, state = _working(root, selected)
    for path in base.keys() | change.keys():
        for files in (base, change):
            if path in files and find_secrets(files[path].decode(errors="replace")):
                raise Refusal("credential_detected")
        if Path(path).name in CONFIG:
            if base.get(path) != change.get(path):
                raise Refusal("configuration_changed")
            _check_config(Path(path).name, change[path])
    original = identity(base)
    tests = {}
    for name in sorted(selected):
        if name not in change or (name in base and change[name] != base[name]):
            raise Refusal("test_changed")
        if name not in base:
            # Reject mixed implementation/test modules instead of overlaying arbitrary source.
            try:
                tree = ast.parse(change[name])
            except SyntaxError:
                raise Refusal("invalid_test") from None
            statements = tree.body[1:] if ast.get_docstring(tree) is not None else tree.body
            if any(
                not isinstance(x, (ast.Import, ast.ImportFrom))
                and not (isinstance(x, ast.FunctionDef) and x.name.startswith("test_"))
                for x in statements
            ):
                raise Refusal("separate_test")
        tests[name] = {
            "source": "shared" if name in base else "candidate",
            "digest": digest(change[name]),
            "modules": _target(name, change, base),
        }
        base[name] = change[name]
    manifest = {
        "base_commit": base_id,
        "base": original,
        "candidate": identity(change),
        "state": state,
        "tests": tests,
        "nodes": nodes,
    }
    return manifest, {"base": base, "candidate": change}


def materialize(folder, files):
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(data)
    if any(_read(folder, k) != v for k, v in files.items()):
        raise Refusal("source_drift")
