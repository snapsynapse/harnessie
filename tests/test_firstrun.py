from harness.firstrun import (
    check_python,
    check_sandbox,
    guided_first_run,
    key_guidance,
    run_mock_verification,
)
from harness.init_project import init_project


def test_check_python_passes_on_supported_interpreter():
    # The test suite itself requires 3.11+, so this must be True here.
    ok, msg = check_python()
    assert ok is True
    assert "3.11" in msg


def test_check_sandbox_returns_message_either_way():
    ok, msg = check_sandbox()
    assert isinstance(ok, bool)
    assert msg.strip()
    if not ok:
        # a missing backend must be framed as protection, not breakage
        assert "fail closed" in msg or "fail-closed" in msg.lower()


def test_key_guidance_mock_config_needs_no_key(tmp_path):
    init_project(tmp_path)
    ok, msg = key_guidance(tmp_path / "config" / "models.yaml")
    assert ok is True
    assert "No API key needed" in msg
    assert "zero dollars" in msg


def test_key_guidance_real_provider_names_env_var(tmp_path):
    cfg = tmp_path / "models.yaml"
    cfg.write_text(
        "tiers:\n"
        "  mid:\n"
        "    provider: anthropic\n"
        "    model_id: claude-sonnet-5\n"
        "    api_key_env: ANTHROPIC_API_KEY\n",
        encoding="utf-8")
    ok, msg = key_guidance(cfg)
    assert ok is True
    assert "export ANTHROPIC_API_KEY" in msg
    assert "never store" in msg.lower()


def test_mock_verification_is_green_and_zero_dollar(tmp_path):
    init_project(tmp_path)
    ok, msg = run_mock_verification(tmp_path)
    assert ok is True
    assert "billed\nnothing" in msg or "billed nothing" in msg.replace("\n", " ")


def test_guided_first_run_is_ready_after_scaffold(tmp_path):
    init_project(tmp_path)
    ready, report = guided_first_run(tmp_path)
    assert ready is True
    assert "Guided first run" in report
    assert "harnessie eval evals/baseline.yaml" in report
    assert "harnessie run " not in report
    # every readiness line is present
    for label in ("Python:", "Sandbox:", "API keys:", "First run:"):
        assert label in report


def test_default_scaffold_guides_to_runnable_offline_check(tmp_path, capsys):
    from harness.cli import main

    args = ["--root", str(tmp_path)]
    assert main([*args, "init", "demo"]) == 0
    lines = capsys.readouterr().out.splitlines()
    commands = [line.strip() for line in lines if line.strip().startswith("harnessie ")]
    assert commands == ["harnessie eval evals/baseline.yaml"]
    assert main(["--root", str(tmp_path / "demo"), *commands[0].split()[1:]]) == 0
    assert not (tmp_path / "demo" / "runs").exists()


def test_unscripted_mock_plan_halt_in_summary_and_report(tmp_path, capsys):
    import json

    from harness.cli import main

    init_project(tmp_path)
    args = ["--root", str(tmp_path)]
    assert main([*args, "run", "workflows/build-and-verify.yaml", "--goal", "hello"]) == 2
    summary = capsys.readouterr().out
    run, = (tmp_path / "runs").iterdir()
    events = [json.loads(row) for row in (run / "events.jsonl").read_text().splitlines()]
    phase, = [event for event in events if event["kind"] == "phase_done"]
    assert phase["phase"] == "plan" and phase["status"] == "needs_human"
    assert phase["halt_reason"] == "mock_no_action"
    assert main([*args, "report", run.name]) == 0
    for text in (summary, capsys.readouterr().out):
        assert "mock" in text.lower() and "config/models.yaml" in text
        assert "harnessie resume" not in text
    assert not list((tmp_path / "workspace").iterdir())


def test_configured_provider_keeps_workflow_guidance_without_inference(tmp_path):
    init_project(tmp_path)
    path = tmp_path / "config" / "models.yaml"
    path.write_text("tiers:\n  mid: {provider: openai-compat, model_id: local}\n")
    ready, report = guided_first_run(tmp_path)
    assert ready
    assert "harnessie run workflows/build-and-verify.yaml" in report
    assert "harnessie report" in report
    assert not (tmp_path / "runs").exists()


def test_empty_tiers_do_not_suggest_workflow(tmp_path):
    init_project(tmp_path)
    (tmp_path / "config" / "models.yaml").write_text("tiers: {}\n")
    ready, report = guided_first_run(tmp_path)
    assert ready  # offline baseline can still run
    assert "config/models.yaml" in report
    assert "harnessie run " not in report
