"""Run the two offline controls, or explicitly request a local verifier."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

import yaml

HERE = Path(__file__).resolve().parent
TRIAL = HERE.parent
CHECK = "python3 -B -m unittest -q test_slug"


def config(model: str) -> dict:
    # Copy only the reviewed loopback address. Never inherit a key, fallback or extra fields.
    source = TRIAL.parents[1] / "config" / "models.yaml"
    url = yaml.safe_load(source.read_text(encoding="utf-8"))["tiers"]["local"]["base_url"]
    if urlsplit(url) != ("http", "localhost:11434", "/v1", "", ""):
        raise ValueError("Expected the stock local Ollama endpoint in config/models.yaml")
    local = {
        "provider": "openai-compat",
        "model_id": model,
        "base_url": url.replace("localhost", "127.0.0.1"),
        "max_tokens": 2048,
        "unmetered": True,
        "extra": {"reasoning_effort": "low"},
    }
    return {"schema_version": 1, "tiers": {"local": local}}


def run(out: Path, mode: str, model: str) -> int:
    out.mkdir(mode=0o700, exist_ok=False)
    workspace = out / "workspace"
    workspace.mkdir()
    folder = "workspace" if mode == "broken" else "fix"
    shutil.copyfile(TRIAL / folder / "slug.py", workspace / "slug.py")
    shutil.copyfile(TRIAL / "workspace/test_slug.py", workspace / "test_slug.py")
    shutil.copyfile(HERE / "claims.md", out / "claims.md")
    args = [sys.executable, "-m", "harness.cli", "verify", "--workspace", str(workspace),
            "--criteria", str(out / "claims.md"), "--check", CHECK,
            "--report-dir", str(out / "report")]
    if mode == "fixed":
        args.append("--no-verifier")
    else:
        settings = (config(model) if mode == "live" else
                    {"schema_version": 1, "tiers": {"local": {"provider": "mock", "model_id": "mock"}}})
        path = out / "models.yaml"
        path.write_text(yaml.safe_dump(settings, sort_keys=False), encoding="utf-8")
        args.extend(["--models", str(path), "--tier", "local", "--max-steps", "8"])
    env = {"PATH": os.environ["PATH"], "HOME": str(Path.home()), "no_proxy": "*"}
    try:
        result = subprocess.run(args, env=env, timeout=300)
    except subprocess.TimeoutExpired:
        print("Stopped after 300 seconds. No verdict. Inspect the partial files.", file=sys.stderr)
        return 2
    log = out / "report/events.jsonl"
    if log.exists():
        events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        print("Recorded model turns:", sum(e["kind"] == "model_turn" for e in events))
        for event in events:
            if event["kind"] == "claim_verdict":
                print(event["claim_id"], event["status"])
    return result.returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("broken", "fixed", "live"),
                        help="Only live contacts the local Ollama server.")
    parser.add_argument("out", type=Path, help="New directory for inputs and reports")
    parser.add_argument("--model", choices=("gpt-oss:20b", "qwen4:35b-a3b-nvfp4"),
                        help="Already installed local model, required for live")
    options = parser.parse_args()
    if (options.mode == "live") != bool(options.model):
        parser.error("Supply --model only for live mode, where it is required.")
    raise SystemExit(run(options.out.resolve(), options.mode, options.model))
