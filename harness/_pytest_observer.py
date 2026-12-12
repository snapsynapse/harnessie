"""Standalone child program. Executed with project Python -I -B inside the sandbox."""

import json
import sys
from pathlib import Path

import pytest


def main():
    node, names, challenge, checkout = sys.argv[1:]
    root = Path.cwd()
    modules = json.loads(names)
    sys.path[:0] = [str(root / "src"), str(root)]
    report = {
        "pytest": pytest.__version__,
        "python": sys.version,
        "node": node,
        "collected": [],
        "phases": [],
        "errors": [],
        "challenge": challenge,
    }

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

    class Observe:
        def pytest_collection_finish(self, session):
            report["collected"] = [i.nodeid for i in session.items]
            report["plugins"] = sorted(
                name for name, _ in session.config.pluginmanager.list_name_plugin()
            )

        def pytest_collectreport(self, report):
            if report.failed:
                errors.append("collection")

        def pytest_internalerror(self):
            errors.append("internal")

        @pytest.hookimpl(hookwrapper=True, tryfirst=True)
        def pytest_runtest_makereport(self, item, call):
            result = (yield).get_result()
            phase = {
                "node": item.nodeid,
                "when": call.when,
                "outcome": result.outcome,
                "expected": hasattr(result, "wasxfail")
                or item.get_closest_marker("xfail") is not None,
            }
            if call.when == "call":
                phase["origins"] = origins()
                phase["live"] = live_imports()
            if call.excinfo is not None and call.excinfo.type is AssertionError:
                frame = call.excinfo.traceback[-1]
                if Path(frame.path).resolve() == root / node.split("::")[0]:
                    phase["assertion"] = [frame.lineno, str(call.excinfo.value)]
            report["phases"].append(phase)

    errors = report["errors"]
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
            str(root.parent / "pytest.ini"),
            node,
        ],
        plugins=[Observe()],
    )
    report.update(exit=int(code), final=origins(), live=live_imports())
    print("\nHARNESSIE_RESULT " + json.dumps(report), flush=True)
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
