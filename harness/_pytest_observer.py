"""Standalone child program. Executed with project Python -I -B inside the sandbox."""

import ast
import inspect
import json
import sys
from pathlib import Path


def finish(report, code):
    report["exit"] = int(code)
    print("\nHARNESSIE_RESULT " + json.dumps(report), flush=True)
    return int(code)


def main():
    node, names, challenge, checkout = sys.argv[1:]
    root = Path.cwd()
    test_file, function = node.split("::")
    config_file = root.parent / "pytest.ini"
    modules = json.loads(names)
    errors = []
    report = {
        "python": sys.version,
        "node": node,
        "collected": [],
        "deselected": [],
        "phases": [],
        "logged": [],
        "plugins": [],
        "configuration": [],
        "errors": errors,
        "challenge": challenge,
        "warnings": 0,
        "limit": None,
        "session_exit": None,
    }
    try:
        import pytest
    except ImportError as exc:
        errors.append("pytest_unavailable")
        report["import_error"] = str(exc)
        return finish(report, 1)

    report["pytest"] = pytest.__version__
    pytest_root = Path(pytest.__file__).resolve().parent.parent / "_pytest"
    sys.path[:0] = [str(root / "src"), str(root)]

    def origins():
        return {name: getattr(sys.modules.get(name), "__file__", None) for name in modules}

    def live_imports():
        live = {}
        for name, module in list(sys.modules.items()):
            path = getattr(module, "__file__", None)
            if not isinstance(path, str):
                continue
            origin = Path(path).resolve()
            if origin.is_relative_to(checkout) and not (
                Path(sys.prefix).is_relative_to(checkout)
                and origin.is_relative_to(sys.prefix)
                and "site-packages" in origin.parts
            ):
                live[name] = str(origin)
        return live

    def record_config(config):
        option = config.option
        report["configuration"].append(
            {
                "root": str(config.rootpath),
                "ini": str(config.inipath),
                "args": list(config.args),
                "importmode": option.importmode,
                "collect_only": option.collectonly,
                "keyword": option.keyword,
                "mark": option.markexpr,
            }
        )
        if hasattr(pytest.ExitCode, "MAX_WARNINGS_ERROR"):
            limit = option.max_warnings
            if limit is None:
                limit = config.getini("max_warnings") or None
            if limit is not None:
                report["limit"] = int(limit)
                errors.append("warning_policy_changed")

    def check_identity(item):
        # A collection hook can retain nodeid while replacing the function.
        obj = getattr(item, "obj", None)
        if (
            item.nodeid != node
            or item.path != root / test_file
            or not inspect.isfunction(obj)
            or obj.__code__.co_name != function
            or Path(obj.__code__.co_filename) != item.path
            or getattr(item.module, function, None) is not obj
        ):
            errors.append("discovery_override")

    class Observe:
        def pytest_plugin_registered(self, plugin, plugin_name, manager):
            if plugin is self:
                return
            module = inspect.getmodule(
                plugin if inspect.ismodule(plugin) or inspect.isclass(plugin) else type(plugin)
            )
            path = getattr(module, "__file__", None)
            origin = Path(path).resolve() if path else None
            report["plugins"].append([plugin_name, str(origin)])
            if origin and origin.is_relative_to(pytest_root):
                return
            if origin and origin.name == "conftest.py" and origin.is_relative_to(root):
                # First-result hooks can acknowledge execution without calling the test.
                hooks = {hook.name for hook in manager.get_hookcallers(plugin) or ()}
                if hooks & {"pytest_pyfunc_call", "pytest_runtest_protocol", "pytest_runtestloop"}:
                    errors.append("execution_override")
                return
            errors.append("unexpected_plugin")

        def pytest_collection_finish(self, session):
            record_config(session.config)
            report["collected"] = [i.nodeid for i in session.items]
            for item in session.items:
                check_identity(item)

        @pytest.hookimpl(trylast=True)
        def pytest_runtest_call(self, item):
            check_identity(item)

        def pytest_deselected(self, items):
            report["deselected"].extend(i.nodeid for i in items)

        @pytest.hookimpl(hookwrapper=True, tryfirst=True)
        def pytest_pyfunc_call(self, pyfuncitem):
            # Only watch the selected function, inside this disposable process.
            # An existing debugger or coverage tracer keeps ownership of its hook.
            if sys.gettrace() is not None or not inspect.isfunction(pyfuncitem.obj):
                errors.append("trace_unavailable")
                yield
                return
            code = pyfuncitem.obj.__code__
            reached = set()

            def trace(frame, event, arg):
                if frame.f_code is not code:
                    return None
                if event == "line":
                    reached.add(frame.f_lineno)
                return trace

            sys.settrace(trace)
            try:
                yield
            finally:
                if sys.gettrace() is not trace:
                    errors.append("trace_unavailable")
                sys.settrace(None)
            report["assertions"] = sorted(reached & assertion_lines)

        def pytest_collectreport(self, report):
            if report.failed:
                errors.append("collection_error")

        def pytest_internalerror(self):
            errors.append("runner_error")

        def pytest_keyboard_interrupt(self, excinfo):
            if getattr(excinfo.value, "returncode", None) is not None:
                errors.append("custom_exit")

        def pytest_warning_recorded(self):
            report["warnings"] += 1

        @pytest.hookimpl(tryfirst=True)
        def pytest_sessionfinish(self, session, exitstatus):
            report["session_exit"] = int(exitstatus)
            record_config(session.config)

        @pytest.hookimpl(hookwrapper=True, tryfirst=True)
        def pytest_runtest_logreport(self, report):
            yield
            logged.append([report.nodeid, report.when, report.outcome])

        @pytest.hookimpl(hookwrapper=True, tryfirst=True)
        def pytest_runtest_makereport(self, item, call):
            # Capture the call before other reporting hooks can rewrite it.
            when, exception = call.when, call.excinfo
            result = (yield).get_result()
            marked = item.get_closest_marker("xfail") is not None
            strict_xpass = marked and when == "call" and exception is None and result.failed
            if (
                result.nodeid != item.nodeid
                or result.when != when
                or (
                    not strict_xpass and not result.skipped and (exception is None) != result.passed
                )
            ):
                errors.append("report_conflict")
            phase = {
                "node": item.nodeid,
                "when": when,
                "outcome": result.outcome,
                "expected": hasattr(result, "wasxfail") or strict_xpass,
                "xpass": strict_xpass or (hasattr(result, "wasxfail") and result.passed),
            }
            if when == "call":
                phase["origins"] = origins()
                phase["live"] = live_imports()
            if exception is not None and exception.type is AssertionError:
                frame = exception.traceback[-1]
                if Path(frame.path).resolve() == root / test_file:
                    phase["assertion"] = [frame.lineno, str(exception.value)]
            report["phases"].append(phase)

    # An inline branch or multiple statements on one line make a line event
    # ambiguous. Count only assertions starting a line of their own.
    source = (root / test_file).read_bytes()
    lines = source.splitlines()
    assertion_lines = {
        stmt.lineno
        for stmt in ast.walk(ast.parse(source))
        if isinstance(stmt, ast.Assert)
        and not lines[stmt.lineno - 1][: stmt.col_offset].strip()
        and not lines[stmt.end_lineno - 1][stmt.end_col_offset :].strip().startswith(b";")
    }
    logged = report["logged"]
    code = pytest.main(
        [
            "-q",
            "-s",
            "-p",
            "no:cacheprovider",
            "--import-mode=importlib",
            "--rootdir",
            str(root),
            "--confcutdir",
            str(root),
            "-c",
            str(config_file),
            node,
        ],
        plugins=[Observe()],
    )
    report["final"] = origins()
    report["live"] = live_imports()
    return finish(report, code)


if __name__ == "__main__":
    sys.exit(main())
