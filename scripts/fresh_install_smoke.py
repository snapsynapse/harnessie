#!/usr/bin/env python3
"""Install a built wheel into a fresh venv and exercise public CLI surfaces."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path


def run(
    argv: list[str],
    cwd: Path,
    *,
    expected: int = 0,
    contains: str | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    result = subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if result.returncode != expected:
        raise RuntimeError(
            f"{' '.join(argv)} exited {result.returncode}, expected {expected}\n"
            f"{result.stdout}")
    if contains is not None and contains not in result.stdout:
        raise RuntimeError(
            f"{' '.join(argv)} output did not contain {contains!r}\n"
            f"{result.stdout}")
    return result


def compare_smoke(python: Path, temp: Path) -> None:
    """Run the installed producer with and without the project interpreter."""
    example = Path(__file__).resolve().parents[1] / "examples" / "compare-pytest"
    backend = run([str(python), "-I", "-c",
                   "from harness.sandbox import backend_name; print(backend_name())"], temp)
    if backend.stdout.strip() not in ("seatbelt", "bwrap"):
        print("SKIP installed comparison: no admitted Seatbelt or bubblewrap backend")
        return
    producer = run([str(python), "-I", "-c",
                    'from importlib.metadata import version; print(version("harnessie"))'], temp)
    for label, expected, options in (
        ("without-pytest", 2, []),
        ("with-project-python", 0, ["--python", sys.executable]),
    ):
        nonce = secrets.token_hex(16)
        report = temp / label
        process = subprocess.run(
            [python, "-I", example / "demo.py", "--json", "--nonce", nonce,
             "--report-dir", report, *options],
            cwd=temp, env={k: v for k, v in os.environ.items() if not k.startswith("PYTHON")},
            capture_output=True, check=False, timeout=120,
        )
        if process.returncode != expected:
            raise RuntimeError(f"installed comparison {label} exited {process.returncode}")
        result = json.loads(process.stdout)
        if (result["nonce"] != nonce or result["exit_code"] != expected
                or result != json.loads((report / "receipt.json").read_bytes())
                or result["invocation_id"] not in (report / "receipt.md").read_text()):
            raise RuntimeError(f"installed comparison {label} receipt mismatch")
        if expected == 2:
            if result["operational"]["errors"] != ["pytest_unavailable"] or b"--python" not in process.stderr:
                raise RuntimeError("missing project interpreter guidance")
        else:
            subprocess.run(
                [python, "-I", "-S", example / "read_cafe.py", str(process.returncode),
                 nonce, report / "receipt.json", producer.stdout.strip()],
                input=process.stdout, cwd=temp, check=True,
            )
    print("installed comparison OK: missing pytest refused, project Python passed")


def smoke(wheel: Path) -> None:
    # Bubblewrap replaces /tmp. Its supervisor needs the wheel's Python to be visible.
    parent = Path.home() if sys.platform == "linux" else None
    with tempfile.TemporaryDirectory(prefix="harnessie-install-smoke-", dir=parent) as raw:
        # macOS exposes tempfile's default /var path through a symlink. Use the
        # real fixture root because the exporter deliberately refuses aliases.
        temp = Path(raw).resolve()
        venv = temp / "venv"
        subprocess.run(
            [sys.executable, "-m", "venv", str(venv)], check=True)
        python = venv / "bin" / "python"
        cli = venv / "bin" / "harnessie"
        run(
            [str(python), "-m", "pip", "install", str(wheel)],
            temp,
            contains="Successfully installed",
        )
        help_result = run([str(cli), "--help"], temp)
        for command in (
            "approve-maiden",
            "compare",
            "ownership",
            "observe",
            "export-aidr",
            "verify-inward-manifest",
            "verify-manifest",
        ):
            if command not in help_result.stdout:
                raise RuntimeError(f"installed CLI help omits {command}")

        compare_smoke(python, temp)
        run(
            [str(cli), "eval"],
            temp,
            expected=2,
            contains="refusing a vacuous pass",
        )
        project = temp / "project"
        run(
            [str(cli), "init", str(project), "--no-verify"],
            temp,
            contains="initialized Harnessie project",
        )
        run(
            [str(cli), "--root", str(project), "verify-inward-manifest"],
            temp,
            contains="inward manifest OK",
        )
        run(
            [str(cli), "--root", str(project), "ownership", "draft.txt",
             "--agent", "implementer", "--json"],
            temp,
            contains='"allowed": true',
        )
        run(
            [str(cli), "--root", str(project), "eval"],
            temp,
            contains="eval scorecard:",
        )
        run(
            [str(python), "-c",
             "from pathlib import Path; from harness.events import EventLog; "
             "import sys; log=EventLog(Path(sys.argv[1])/'runs'/'smoke', echo=False); "
             "log.emit('workflow_start', run_id='smoke'); "
             "log.emit('phase_start', phase='work'); "
             "log.emit('phase_done', phase='work', status='needs_human'); "
             "log.emit('workflow_done', statuses={'work':'needs_human'}); log.close()",
             str(project)], temp,
        )
        run([str(cli), "--root", str(project), "observe", "smoke"],
            temp, contains="observed smoke: needs_human")
        demo = Path(__file__).resolve().parents[1] / "examples" / "aidr-export" / "demo.py"
        demo_result = run([str(python), str(demo), "--cli", str(cli)], temp)
        receipt = json.loads(demo_result.stdout)
        imported_module = Path(receipt["harness_module"])
        if not imported_module.is_relative_to(venv):
            raise RuntimeError("mock demo imported Harnessie outside the fresh installation")
        if receipt["status"] != "passed" or receipt["resume_status"] != "needs_arbitration" \
                or receipt["live_model_calls"] != 0:
            raise RuntimeError("installed mock export walkthrough did not satisfy its contract")



def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("wheel")
    args = parser.parse_args()
    wheel = Path(args.wheel).resolve()
    if not wheel.is_file():
        print(f"wheel not found: {wheel}", file=sys.stderr)
        return 2
    try:
        smoke(wheel)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"fresh-install smoke FAILED: {exc}", file=sys.stderr)
        return 2
    print(f"fresh-install smoke OK: {wheel.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
