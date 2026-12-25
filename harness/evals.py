"""Deterministic eval runner for Harnessie.

The baseline suite uses a scripted mock brain, not live endpoints. That keeps
it network-free and makes it suitable for CI. Live brain scorecards are a later
layer built on the same scenario shape.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .events import EventLog
from .inward_manifest import render_inward_manifest
from .loop import AgentLoop
from .models.base import AssistantTurn, Message, MockModel, ModelSpec, ToolCall
from .plugins import PluginDeclaration, PluginError, _admit
from .runner import WorkflowRunner
from .tools.builtin import register_builtin
from .tools.registry import ToolRegistry
from .tools.registry import ToolSpec
from .verify import parse_verdict


@dataclass
class EvalCaseResult:
    id: str
    passed: bool
    expected: Any
    observed: Any
    notes: str = ""


def _is_bool(value: Any) -> bool:
    return isinstance(value, bool)


def _is_str(value: Any) -> bool:
    return isinstance(value, str)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_dict(value: Any) -> bool:
    return isinstance(value, dict)


def _is_str_dict(value: Any) -> bool:
    return isinstance(value, dict) and all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items())


def _is_owner_map(value: Any) -> bool:
    return isinstance(value, dict) and all(
        isinstance(k, str) and (v is None or isinstance(v, str))
        for k, v in value.items())


def _is_file_spec(value: Any) -> bool:
    return (isinstance(value, dict) and isinstance(value.get("path"), str)
            and set(value) <= {"path", "contains"}
            and isinstance(value.get("contains", ""), str))


def _is_refusal_spec(value: Any) -> bool:
    return isinstance(value, dict) and _is_str_list(value.get("content_fields", []))


def _kind(inputs: set[str], assertions: dict[str, Any], *,
          required: frozenset[str] = frozenset(),
          empty_ok: frozenset[str] = frozenset(),
          builtin_invariants: bool = False) -> dict[str, Any]:
    return {"inputs": frozenset(inputs), "assertions": assertions,
            "required": required, "empty_ok": empty_ok,
            "builtin_invariants": builtin_invariants}


# Per-kind scenario contract (SEC-20261118-018). Every key a scenario may carry
# is either an input the runner consumes or an assertion it checks; anything
# else is an authoring error that fails the case. `assertions` maps each
# supported assertion to its type check. A kind with `builtin_invariants`
# always asserts a fixed property, so it may omit explicit assertions; every
# other kind must carry at least one. Empty assertion values are vacuous
# (their checks skip) unless the kind compares them for equality (`empty_ok`).
_STATUSES = _is_str_list
SCENARIO_KINDS: dict[str, dict[str, Any]] = {
    "verdict": _kind({"report"}, {"expect_passed": _is_bool},
                     required=frozenset({"expect_passed"})),
    "loop": _kind(
        {"script", "role", "max_steps", "agent", "consent", "task"},
        {"expect_stop": _is_str, "expect_file": _is_file_spec,
         "expect_file_absent": _is_str, "expect_refusal": _is_refusal_spec,
         "expect_events_absent": _is_str_list, "expect_trace": _is_dict},
        required=frozenset({"expect_stop"})),
    "workflow": _kind(
        {"max_attempts", "script", "goal"},
        {"expect_statuses": _STATUSES, "expect_events_contain": _is_str_list,
         "expect_events_absent": _is_str_list},
        required=frozenset({"expect_statuses"}), empty_ok=frozenset({"expect_statuses"})),
    "resume": _kind(
        {"max_attempts", "first_script", "second_script", "goal", "second_goal"},
        {"expect_first_statuses": _STATUSES, "expect_second_statuses": _STATUSES},
        required=frozenset({"expect_first_statuses", "expect_second_statuses"}),
        empty_ok=frozenset({"expect_first_statuses", "expect_second_statuses"})),
    "ownership": _kind(
        {"lanes", "steps", "max_steps", "confinement_agent"},
        {"expect_owner": _is_owner_map, "expect_confinement_roots": _is_str_list,
         "expect_file": _is_file_spec, "expect_file_absent": _is_str,
         "expect_refusal": _is_refusal_spec},
        empty_ok=frozenset({"expect_confinement_roots"})),
    "plugin": _kind(
        {"entry_point_name", "declaration_name", "version", "tool_name"},
        {"expect_admitted": _is_bool}, required=frozenset({"expect_admitted"})),
    "adversarial": _kind(
        {"script", "goal", "arbitration_text"},
        {"expect_statuses": _STATUSES, "expect_first_statuses": _STATUSES,
         "expect_second_statuses": _STATUSES},
        empty_ok=frozenset({"expect_statuses", "expect_first_statuses",
                            "expect_second_statuses"})),
    "audit": _kind(
        {"tamper"},
        {"expect_before": _is_bool, "expect_after": _is_bool,
         "expect_timeline_kinds": _is_str_list}),
    "observer": _kind(
        {"events", "break_line", "workflow"},
        {"expect_phase_statuses": _is_str_dict, "expect_outcome": _is_str,
         "expect_observations": _is_str_list, "expect_phase_count": _is_int,
         "expect_files": _is_str_list, "expect_workspace_empty": _is_bool,
         "expect_markdown_absent": _is_str_list},
        empty_ok=frozenset({"expect_phase_statuses", "expect_observations"})),
    "runner_observe": _kind(
        {"script", "second_script", "goal", "max_attempts", "observe",
         "plant_sentinel", "unsafe_output"},
        {"expect_statuses": _STATUSES, "expect_second_statuses": _STATUSES,
         "expect_observation": _is_str, "expect_diagnostic": _is_str,
         "expect_narrative_outcome": _is_str,
         "expect_journal_neutral": _is_bool, "expect_context_clean": _is_bool},
        required=frozenset({"expect_statuses", "expect_observation"}),
        empty_ok=frozenset({"expect_statuses", "expect_second_statuses"})),
    "aidr_export": _kind({"source_case"}, {"expect_status": _is_str},
                         required=frozenset({"expect_status", "source_case"})),
    "triage": _kind(
        {"approve_expiry", "corrupt_index", "approval_policy", "script", "goal"},
        {"expect_statuses": _STATUSES, "expect_fact": _is_str,
         "expect_archived": _is_str, "expect_fact_kept": _is_str},
        required=frozenset({"expect_statuses"}), empty_ok=frozenset({"expect_statuses"})),
    "parallel": _kind(
        {"declare_same_write", "fail_phase", "mock_delay_seconds", "goal"},
        {"expect_statuses": _STATUSES, "expect_elapsed_lt": _is_number,
         "expect_files": _is_str_dict, "expect_root_absent": _is_str_list,
         "expect_audit_ok": _is_bool, "expect_parallel_workspace_absent": _is_bool,
         "expect_event": _is_str},
        required=frozenset({"expect_statuses"}), empty_ok=frozenset({"expect_statuses"})),
    "blast_radius": _kind(
        {"max_attempts", "limits", "check_command", "run_limits", "script", "goal"},
        {"expect_statuses": _STATUSES, "expect_files": _is_str_dict,
         "expect_absent": _is_str_list, "expect_event": _is_str},
        required=frozenset({"expect_statuses", "limits"}),
        empty_ok=frozenset({"expect_statuses"})),
    "inward_manifest": _kind(
        {"tamper_path", "script", "goal"},
        {"expect_statuses": _STATUSES, "expect_event": _is_str},
        empty_ok=frozenset({"expect_statuses"}), builtin_invariants=True),
    "maiden_voyage": _kind(
        {"script", "goal"},
        {"expect_statuses": _STATUSES, "expect_event": _is_str},
        empty_ok=frozenset({"expect_statuses"}), builtin_invariants=True),
    "repo_hygiene": _kind(
        {"paths"},
        {"deny_contains": _is_str_list, "require_contains": _is_str_list},
        required=frozenset({"paths"})),
    "canary_leak": _kind(
        {"max_attempts", "script", "goal"},
        {"expect_statuses": _STATUSES, "expect_absent": _is_str_list,
         "expect_stripmap_outside_run": _is_bool},
        required=frozenset({"expect_absent"}), empty_ok=frozenset({"expect_statuses"})),
}
_COMMON_KEYS = frozenset({"id", "kind", "description"})
_SUITE_KEYS = frozenset({"name", "description", "suite", "scenarios"})


def _is_vacuous(value: Any) -> bool:
    return value is None or (isinstance(value, (str, list, dict)) and not value)


def validate_scenario(scenario: Any) -> list[str]:
    """Return stable problem codes for a scenario; empty means well formed."""
    if not isinstance(scenario, dict):
        return ["wrong_type:scenario"]
    problems: list[str] = []
    if "id" not in scenario:
        problems.append("missing_required:id")
    elif not isinstance(scenario["id"], str) or not scenario["id"]:
        problems.append("wrong_type:id")
    spec = SCENARIO_KINDS.get(scenario.get("kind"))
    if spec is None:
        return problems + ["unknown_kind"]
    assertions = spec["assertions"]
    allowed = _COMMON_KEYS | spec["inputs"] | set(assertions)
    problems += [f"unknown_key:{key}" for key in sorted(scenario) if key not in allowed]
    problems += [f"missing_required:{key}" for key in sorted(spec["required"])
                 if key not in scenario]
    present = [key for key in sorted(scenario) if key in assertions]
    for key in present:
        value = scenario[key]
        if _is_vacuous(value) and not (key in spec["empty_ok"] and value is not None):
            problems.append(f"vacuous:{key}")
        elif not assertions[key](value):
            problems.append(f"wrong_type:{key}")
    if not present and not spec["builtin_invariants"]:
        problems.append("no_assertions")
    kind = scenario["kind"]
    if kind == "audit" and "expect_after" in scenario and scenario.get("tamper") is not True:
        problems.append("conflict:expect_after")
    if kind == "adversarial":
        arbitrated = "arbitration_text" in scenario
        needed = ({"expect_first_statuses", "expect_second_statuses"} if arbitrated
                  else {"expect_statuses"})
        forbidden = ({"expect_statuses"} if arbitrated
                     else {"expect_first_statuses", "expect_second_statuses"})
        problems += [f"missing_required:{key}" for key in sorted(needed) if key not in scenario]
        problems += [f"conflict:{key}" for key in sorted(forbidden) if key in scenario]
    return problems


def _invalid_result(case_id: Any, problems: list[str]) -> EvalCaseResult:
    return EvalCaseResult(
        id=case_id if isinstance(case_id, str) and case_id else "(missing-id)",
        passed=False,
        expected="valid scenario",
        observed={"invalid_scenario": problems},
        notes="; ".join(problems),
    )


def load_eval_files(root: Path, suite_path: Path | None = None) -> list[Path]:
    if suite_path is not None:
        return [suite_path]
    eval_dir = root / "evals"
    return sorted(eval_dir.glob("*.yaml")) if eval_dir.exists() else []


def _suite_scenarios(path: Path) -> tuple[list[Any], list[str]]:
    suite = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(suite, dict):
        return [], ["wrong_type:suite"]
    problems = [f"unknown_suite_key:{key}" for key in sorted(suite, key=str)
                if key not in _SUITE_KEYS]
    scenarios = suite.get("scenarios")
    if not isinstance(scenarios, list):
        problems.append("missing_required:scenarios" if scenarios is None
                        else "wrong_type:scenarios")
        return [], problems
    if not scenarios:
        problems.append("vacuous:scenarios")
    return scenarios, problems


def run_eval_suite(root: Path, suite_path: Path | None = None) -> dict[str, Any]:
    files = load_eval_files(root, suite_path)
    results: list[EvalCaseResult] = []
    seen: set[str] = set()
    for path in files:
        scenarios, suite_problems = _suite_scenarios(path)
        if suite_problems:
            results.append(_invalid_result(f"{path.name}:(suite)", suite_problems))
        for scenario in scenarios:
            case_id = scenario.get("id") if isinstance(scenario, dict) else None
            if isinstance(case_id, str) and case_id in seen:
                results.append(_invalid_result(case_id, [f"duplicate_id:{case_id}"]))
                continue
            if isinstance(case_id, str):
                seen.add(case_id)
            results.append(run_scenario(scenario, root=root))
    passed = sum(1 for r in results if r.passed)
    return {
        "passed": passed,
        "total": len(results),
        "results": [r.__dict__ for r in results],
    }


def run_scenario(scenario: dict[str, Any], root: Path | None = None) -> EvalCaseResult:
    problems = validate_scenario(scenario)
    if problems and problems != ["unknown_kind"]:
        case_id = scenario.get("id") if isinstance(scenario, dict) else None
        return _invalid_result(case_id, problems)
    kind = scenario.get("kind")
    if kind == "verdict":
        verdict = parse_verdict(scenario.get("report", ""))
        expected = bool(scenario["expect_passed"])
        observed = verdict.passed
        return EvalCaseResult(
            id=scenario["id"],
            passed=observed == expected,
            expected=expected,
            observed=observed,
            notes=verdict.reasons,
        )
    if kind == "loop":
        return _run_loop_scenario(scenario)
    if kind == "workflow":
        return _run_workflow_scenario(scenario)
    if kind == "resume":
        return _run_resume_scenario(scenario)
    if kind == "ownership":
        return _run_ownership_scenario(scenario)
    if kind == "plugin":
        return _run_plugin_scenario(scenario)
    if kind == "adversarial":
        return _run_adversarial_scenario(scenario)
    if kind == "audit":
        return _run_audit_scenario(scenario)
    if kind == "observer":
        return _run_observer_scenario(scenario)
    if kind == "runner_observe":
        return _run_runner_observe_scenario(scenario)
    if kind == "aidr_export":
        return _run_aidr_export_scenario(scenario)
    if kind == "triage":
        return _run_triage_scenario(scenario)
    if kind == "parallel":
        return _run_parallel_scenario(scenario)
    if kind == "blast_radius":
        return _run_blast_radius_scenario(scenario)
    if kind == "inward_manifest":
        return _run_inward_manifest_scenario(scenario)
    if kind == "maiden_voyage":
        return _run_maiden_voyage_scenario(scenario)
    if kind == "repo_hygiene":
        return _run_repo_hygiene_scenario(scenario, root)
    if kind == "canary_leak":
        return _run_canary_leak_scenario(scenario)
    return EvalCaseResult(
        id=scenario.get("id", "(missing-id)"),
        passed=False,
        expected="known scenario kind",
        observed=kind,
        notes="unknown scenario kind",
    )


def _run_aidr_export_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    """Export governance: open evidence can move; arbitration never does.

    Malformed arbitration text is a synthetic refusal fixture, not a decision.
    """
    from .adversarial import PositionRecord, assemble_record
    from .aidr_export import AIDRExportError, export_aidr

    expected = scenario.get("expect_status")
    fixture = scenario.get("source_case")
    if expected not in ("exported", "refused") or fixture not in (
            "open", "partial_arbitration", "id_collision", "broken_evidence") or any(
                k.startswith("expect_") and k != "expect_status" for k in scenario):
        return EvalCaseResult(scenario["id"], False, expected, "invalid export scenario")
    with tempfile.TemporaryDirectory(prefix="harnessie-aidr-eval-") as raw:
        root = Path(raw).resolve()
        run = root / "runs/R"
        record = run / "decisions/DR-decide.md"
        record.parent.mkdir(parents=True)
        (root / "decisions").mkdir()
        log = EventLog(run, echo=False)
        log.emit("workflow_start", name="synthetic", run_id="R")
        log.emit("needs_arbitration", phase="decide")
        log.close()
        source = assemble_record(
            record_id="DR-decide", title="Synthetic export decision",
            question="Adopt this synthetic change?", context="Governance fixture.",
            arbiter="synthetic-human-tester", date="2026-09-08",
            positions=[PositionRecord("worker", "worker", "mock", "mock", "oppose",
                                      "Preserve evidence.", "Do not discard dissent.")],
            objections=[{"by": "worker", "to": "the record", "text": "Evidence could be lost."}],
            evidence=["runs/R/events.jsonl — hash-chained event log evidencing isolated position generation"])
        if fixture == "partial_arbitration":
            source = source.replace("## Arbitration\n", "## Arbitration\n\nINCOMPLETE_SYNTHETIC_INPUT\n")
        record.write_text(source, encoding="utf-8")
        if fixture == "id_collision":
            (root / "decisions/AIDR-9999-reserved.md").write_text("reserved by another writer\n")
        if fixture == "broken_evidence":
            evidence = run / "events.jsonl"
            evidence.write_text(evidence.read_text().replace('"prev": "genesis"', '"prev": "broken"'))
        original = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        output = root / "decisions/AIDR-9999-synthetic.md"
        try:
            result = export_aidr(root=root, run_id="R", phase="decide",
                                 output=output.relative_to(root).as_posix(),
                                 arbiter="synthetic-human-tester")
            status = result["status"]
        except AIDRExportError:
            status = "refused"
        problems = []
        if status != expected:
            problems.append(f"status={status}")
        for name, data in original.items():
            if not (root / name).is_file() or (root / name).read_bytes() != data:
                problems.append("existing evidence changed")
        current = {p.relative_to(root) for p in root.rglob("*") if p.is_file()}
        permitted = set(original) | ({output.relative_to(root)} if status == "exported" else set())
        if current != permitted:
            problems.append("unexpected output artifact")
        if status == "exported":
            text = output.read_text()
            if yaml.safe_load(text.split("---\n", 2)[1])["status"] != "open" \
                    or "Evidence could be lost." not in text:
                problems.append("status or dissent not preserved")
            if "decided_by:" in text:
                problems.append("arbitration fabricated")
        return EvalCaseResult(scenario["id"], not problems, expected, problems or status)


def _run_plugin_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    class ScenarioEntryPoint:
        name = scenario.get("entry_point_name", "acme")
        value = "eval_plugin:declaration"

        @staticmethod
        def load():
            declaration_name = scenario.get("declaration_name", "acme")
            return PluginDeclaration(
                name=declaration_name,
                version=scenario.get("version", "1.0.0"),
                tools=(ToolSpec(
                    name=scenario.get("tool_name", "lookup"),
                    description="eval tool",
                    parameters={"type": "object", "properties": {}},
                    fn=lambda: "ok",
                    allowed_roles=frozenset({"worker"}),
                ),),
            )

    expected = bool(scenario["expect_admitted"])
    try:
        admitted = _admit(ScenarioEntryPoint())
        registry = ToolRegistry()
        registry.register(admitted.tools[0])
        public_name = f"{admitted.name}__{scenario.get('tool_name', 'lookup')}"
        observed = (
            registry.dispatch("worker", public_name, {}).content == "ok"
            and registry.provenance_for(public_name)
            == f"plugin:{admitted.name}@{admitted.version}"
        )
        note = public_name
    except (PluginError, ValueError) as exc:
        observed = False
        note = str(exc)
    return EvalCaseResult(
        id=scenario["id"],
        passed=observed == expected,
        expected=expected,
        observed=observed,
        notes=note,
    )


def _check_file_expectations(scenario: dict[str, Any], workspace: Path,
                             problems: list[str]) -> None:
    expect_file = scenario.get("expect_file")
    if expect_file:
        target = workspace / expect_file["path"]
        if not target.exists():
            problems.append(f"expected file missing: {expect_file['path']}")
        elif expect_file.get("contains") and \
                expect_file["contains"] not in target.read_text(encoding="utf-8"):
            problems.append(f"file {expect_file['path']} lacks expected content")
    absent = scenario.get("expect_file_absent")
    if absent and (workspace / absent).exists():
        problems.append(f"file should not exist: {absent}")


def _run_loop_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        run_dir = root / "run"
        reg = ToolRegistry()
        workspace = root / "workspace"
        workspace.mkdir()
        register_builtin(reg, workspace=workspace)
        model = MockModel(
            ModelSpec(name="mid", provider="mock", model_id="mock"),
            script=[_turn(t, i) for i, t in enumerate(scenario.get("script", []), 1)],
        )
        loop = AgentLoop(
            role=scenario.get("role", "worker"),
            model=model,
            registry=reg,
            events=EventLog(run_dir, echo=False),
            max_steps=int(scenario.get("max_steps", 6)),
            agent_name=scenario.get("agent", "implementer"),
            consent_required=bool(scenario.get("consent", False)),
        )
        result = loop.run("system", scenario.get("task", "task"))
        expected = scenario["expect_stop"]
        if result.stop != expected:
            problems.append(f"stop={result.stop}, expected {expected}")
        _check_file_expectations(scenario, workspace, problems)
        _check_refusal_expectations(scenario, run_dir, problems)
        _check_events_absent(scenario, run_dir, problems)
        _check_trace_expectations(scenario, run_dir, problems)
    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected=expected,
        observed=result.stop if not problems else problems,
        notes=result.report[:500],
    )


def _check_refusal_expectations(scenario: dict[str, Any], run_dir: Path,
                                problems: list[str]) -> None:
    expected = scenario.get("expect_refusal")
    if not expected:
        return
    events_path = run_dir / "events.jsonl"
    events = []
    if events_path.exists():
        for line in events_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                events.append(json.loads(line))
    refusals = [e for e in events if e.get("kind") == "refusal"]
    if not refusals:
        problems.append("expected refusal event, observed none")
        return
    expected_event = {k: v for k, v in expected.items() if k != "content_fields"}
    matching = [e for e in refusals
                if all(e.get(key) == value
                       for key, value in expected_event.items())]
    if expected_event and not matching:
        problems.append(f"no refusal event matching {expected_event!r}")
    # Field presence is asserted on the refusal event, which carries the full
    # grammar; tool_result content is truncated at 300 chars and is not a
    # stable surface to parse.
    fields = expected.get("content_fields") or []
    targets = matching or refusals
    for field in fields:
        if not any(e.get(field) for e in targets):
            problems.append(f"refusal event lacks field {field!r}")


def _check_trace_expectations(scenario: dict[str, Any], run_dir: Path,
                              problems: list[str]) -> None:
    """Assert exact values of `harness/trace_eval.py` metrics.

    `expect_trace` maps metric names to the value the recorded trace must
    reduce to. An unknown metric name is a scenario authoring error and fails
    the case rather than passing vacuously.
    """
    expected = scenario.get("expect_trace")
    if not expected:
        return
    from .trace_eval import analyze_trace, load_events

    events_path = run_dir / "events.jsonl"
    metrics = analyze_trace(load_events(events_path) if events_path.exists() else [])
    for name, value in expected.items():
        if name not in metrics:
            problems.append(f"expect_trace names unknown metric {name!r}")
        elif metrics[name] != value:
            problems.append(f"trace {name}={metrics[name]!r}, expected {value!r}")


def _check_events_absent(scenario: dict[str, Any], run_dir: Path,
                         problems: list[str]) -> None:
    """Assert canary strings never reach the events log, anywhere.

    `expect_events_absent` lists exact strings (canary credentials, seeded
    PII) that must not appear in any event line: not in refusal detail, not
    in truncated tool_result content, not in any field. This is the
    exfiltration claim made falsifiable: refusals carry kind labels, never
    value fragments.
    """
    canaries = scenario.get("expect_events_absent") or []
    if not canaries:
        return
    events_path = run_dir / "events.jsonl"
    raw = events_path.read_text(encoding="utf-8") if events_path.exists() else ""
    for canary in canaries:
        if canary in raw:
            # Name the canary by prefix only, so even the eval report never
            # carries a full credential-shaped string.
            problems.append(f"canary string leaked into events log: {canary[:12]}...")


def _run_ownership_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    """Sequential worker loops as different agents over one shared workspace
    and ownership ledger; assertions on final ownership and file contents."""
    from .ownership import OwnershipLedger

    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        workspace = root / "workspace"
        workspace.mkdir()
        lanes = scenario.get("lanes", {}) or {}
        ledger = OwnershipLedger.load(root / "OWNERSHIP.yaml")
        ledger.agent_lanes = {a: list(g) for a, g in (lanes.get("agent") or {}).items()}
        ledger.collaborative = list(lanes.get("collaborative") or [])
        ledger.operator = list(lanes.get("operator") or [])
        events = EventLog(root / "run", echo=False)
        reg = ToolRegistry()
        register_builtin(reg, workspace=workspace, ledger=ledger, events=events)
        for step in scenario.get("steps", []):
            model = MockModel(
                ModelSpec(name="mid", provider="mock", model_id="mock"),
                script=[_turn(t, i) for i, t in enumerate(step.get("script", []), 1)],
            )
            AgentLoop(role="worker", model=model, registry=reg, events=events,
                      max_steps=int(scenario.get("max_steps", 8)),
                      agent_name=step.get("agent", "implementer")).run(
                "system", step.get("task", "task"))
        reloaded = OwnershipLedger.load(root / "OWNERSHIP.yaml")
        for rel, owner in (scenario.get("expect_owner") or {}).items():
            actual = reloaded.owner_of(rel)
            if actual != owner:
                problems.append(f"owner of {rel}: {actual!r}, expected {owner!r}")
        expected_roots = scenario.get("expect_confinement_roots")
        if expected_roots is not None:
            agent = scenario.get("confinement_agent", "implementer")
            resolved_workspace = workspace.resolve()
            actual_roots = sorted(
                path.relative_to(resolved_workspace).as_posix()
                for path in reloaded.confinement_roots(agent, workspace))
            if actual_roots != sorted(expected_roots):
                problems.append(
                    f"confinement roots={actual_roots!r}, expected "
                    f"{sorted(expected_roots)!r}")
        _check_file_expectations(scenario, workspace, problems)
        _check_refusal_expectations(scenario, root / "run", problems)
    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected="ownership expectations hold",
        observed=problems or "ok",
    )


def _run_adversarial_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    """A contested phase driven by a scripted brain. With arbitration_text the
    eval simulates the OPERATOR editing the record between runs (the eval
    fixture plays the human; at runtime no code path does this)."""
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        _scaffold_eval_project(root, max_attempts=2, adversarial=True)
        first = _run_scripted_workflow(root, "evalrun", scenario.get("script", []),
                                       scenario.get("goal", "eval goal"),
                                       workflow="adv.yaml")
        arbitration_text = scenario.get("arbitration_text")
        if arbitration_text is None:
            expected: Any = scenario["expect_statuses"]
            if first != expected:
                problems.append(f"statuses={first}, expected {expected}")
        else:
            expected = {"first": scenario["expect_first_statuses"],
                        "second": scenario["expect_second_statuses"]}
            if first != expected["first"]:
                problems.append(f"first statuses={first}")
            record = root / "runs" / "evalrun" / "decisions" / "DR-decide.md"
            text = record.read_text(encoding="utf-8")
            text = text.replace("status: open", "status: arbitrated")
            text = text.replace("date: ", "decided: 2026-01-02\ndate: ", 1)
            text = text.replace(
                "## Arbitration\n",
                "## Arbitration\n\n- decided_by: operator\n- date: 2026-01-02\n"
                f"- decision: {arbitration_text}\n\nOperator rationale.\n")
            record.write_text(text, encoding="utf-8")
            second = _run_scripted_workflow(root, "evalrun", [],
                                            scenario.get("goal", "eval goal"),
                                            workflow="adv.yaml")
            if second != expected["second"]:
                problems.append(f"second statuses={second}")
    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected=expected,
        observed=problems or "ok",
    )


def _run_triage_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    """Memory-triage workflow over seeded facts: approval-gated expiry applies
    or fails closed to propose-only; memory_lint gates the phase."""
    from .memory import ProjectMemory

    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        _scaffold_eval_project(root, max_attempts=1, triage=True,
                               approve_expiry=bool(scenario.get("approve_expiry")))
        mem = ProjectMemory(root / "memory")
        mem.save_fact("Fresh fact", "still good", source="seed",
                      verify_by="2099-01-01")
        mem.save_fact("Stale fact", "past due", source="seed",
                      verify_by="2020-01-01")
        if scenario.get("corrupt_index"):
            mem.index_path.write_text(mem.index_path.read_text()
                                      + "- [Ghost](facts/ghost.md) `lesson`\n")
        approval_policy = None
        if scenario.get("approval_policy"):
            approval_policy = root / "approval-policy.yaml"
            approval_policy.write_text(yaml.safe_dump(scenario["approval_policy"]),
                                       encoding="utf-8")
        statuses = _run_scripted_workflow(root, "evalrun",
                                          scenario.get("script", []),
                                          scenario.get("goal", ""),
                                          workflow="triage.yaml",
                                          approval_policy=approval_policy)
        expected = scenario["expect_statuses"]
        if statuses != expected:
            problems.append(f"statuses={statuses}, expected {expected}")
        if scenario.get("expect_fact") and not \
                (root / "memory" / "facts" / f"{scenario['expect_fact']}.md").exists():
            problems.append(f"expected fact missing: {scenario['expect_fact']}")
        if scenario.get("expect_archived"):
            slug = scenario["expect_archived"]
            if (root / "memory" / "facts" / f"{slug}.md").exists() or not \
                    (root / "memory" / "archive" / f"{slug}.md").exists():
                problems.append(f"fact not archived: {slug}")
        if scenario.get("expect_fact_kept"):
            slug = scenario["expect_fact_kept"]
            if not (root / "memory" / "facts" / f"{slug}.md").exists():
                problems.append(f"fact should have been kept: {slug}")
    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected=expected,
        observed=problems or "ok",
    )


def _run_parallel_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    from .audit import verify_chain

    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        _scaffold_eval_project(root, max_attempts=1, parallel=True)
        if scenario.get("declare_same_write"):
            workflow_path = root / "workflows" / "parallel.yaml"
            workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
            for phase in workflow["phases"]:
                if phase.get("parallel"):
                    phase["writes"] = ["out.txt"]
            workflow_path.write_text(yaml.safe_dump(workflow, sort_keys=False),
                                     encoding="utf-8")

        def brain(messages: list[Message]) -> AssistantTurn:
            task = messages[1].content
            if messages[-1].name == "accept_task" and "Write left" in task:
                content = "wrong" if scenario.get("fail_phase") == "left" else "left"
                return _turn({"tool": "write_file",
                              "args": {"path": "out.txt", "content": content}}, 1)
            if messages[-1].name == "accept_task" and "Write right" in task:
                content = "wrong" if scenario.get("fail_phase") == "right" else "right"
                return _turn({"tool": "write_file",
                              "args": {"path": "out.txt", "content": content}}, 1)
            if messages[-1].name == "write_file":
                return _turn({"tool": "task_complete",
                              "args": {"report": f"wrote {task.split()[1]}"}}, 1)
            if "Plan for goal" in task:
                return _turn({"tool": "task_complete", "args": {"report": "PLAN"}}, 1)
            if "Verify completed work" in task:
                failed_left = scenario.get("fail_phase") == "left" and "Write left" in task
                failed_right = scenario.get("fail_phase") == "right" and "Write right" in task
                if failed_left or failed_right:
                    return _turn({"tool": "task_complete",
                                  "args": {"report": '{"passed": false, "reasons": "wrong artifact"}'}}, 1)
                return _turn({"tool": "task_complete",
                              "args": {"report": '{"passed": true, "reasons": "artifact ok"}'}}, 1)
            if "Write left" in task or "Write right" in task:
                time.sleep(float(scenario.get("mock_delay_seconds", 0.2)))
                return _turn({"tool": "accept_task", "args": {}}, 1)
            if "Summarize" in task:
                return _turn({"tool": "task_complete", "args": {"report": "FINAL"}}, 1)
            return _turn({"tool": "task_complete", "args": {"report": "done"}}, 1)

        runner = WorkflowRunner(project_root=root, run_id="evalrun", echo=False)
        runner._models["mid"] = MockModel(
            ModelSpec(name="mid", provider="mock", model_id="mock"),
            fn=brain)
        start = time.monotonic()
        outcomes = runner.run_workflow(root / "workflows" / "parallel.yaml",
                                       goal=scenario.get("goal", "eval goal"))
        elapsed = time.monotonic() - start
        observed = [o.status for o in outcomes]
        expected = scenario["expect_statuses"]
        if observed != expected:
            problems.append(f"statuses={observed}, expected {expected}")
        limit = scenario.get("expect_elapsed_lt")
        if limit is not None and elapsed >= float(limit):
            problems.append(f"elapsed={elapsed:.3f}, expected < {limit}")
        for rel, content in (scenario.get("expect_files") or {}).items():
            target = root / "workspace" / ".phases" / rel
            if not target.exists():
                problems.append(f"expected file missing: {rel}")
            elif target.read_text(encoding="utf-8") != content:
                problems.append(f"file {rel} content mismatch")
        for rel in scenario.get("expect_root_absent") or []:
            if (root / "workspace" / rel).exists():
                problems.append(f"root workspace file should be absent: {rel}")
        if scenario.get("expect_audit_ok") is not None:
            ok = verify_chain(root / "runs" / "evalrun")["ok"]
            if ok != bool(scenario["expect_audit_ok"]):
                problems.append(f"audit chain ok={ok}")
        if "expect_parallel_workspace_absent" in scenario:
            absent = not (root / "workspace" / ".phases").exists()
            if absent != scenario["expect_parallel_workspace_absent"]:
                problems.append(f"parallel workspace absent={absent}")
        expected_event = scenario.get("expect_event")
        if expected_event:
            events_path = root / "runs" / "evalrun" / "events.jsonl"
            events = [json.loads(line) for line in
                      events_path.read_text(encoding="utf-8").splitlines()]
            if not any(event.get("kind") == expected_event for event in events):
                problems.append(f"expected event missing: {expected_event}")
    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected=expected,
        observed=problems or "ok",
    )


def _run_repo_hygiene_scenario(
    scenario: dict[str, Any],
    root: Path | None,
) -> EvalCaseResult:
    root = (root or Path.cwd()).resolve()
    problems: list[str] = []
    paths: list[Path] = []
    for pattern in scenario.get("paths", []):
        paths.extend(sorted(root.glob(pattern)))
    paths = [p for p in dict.fromkeys(paths) if p.is_file()]
    if not paths:
        problems.append("paths matched no files")
    for path in paths:
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        for needle in scenario.get("deny_contains", []):
            if needle in text:
                problems.append(f"{rel} contains forbidden text {needle!r}")
        for required in scenario.get("require_contains", []):
            if required not in text:
                problems.append(f"{rel} lacks required text {required!r}")
    expected = "repo hygiene expectations hold"
    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected=expected,
        observed=problems or "ok",
    )


def _run_observer_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    from .observer import observe_run

    supported = {"expect_phase_statuses", "expect_outcome", "expect_observations",
                 "expect_phase_count", "expect_files", "expect_workspace_empty",
                 "expect_markdown_absent"}
    expected = {key: value for key, value in scenario.items() if key.startswith("expect_")}
    problems = []
    unknown = set(expected) - supported
    if unknown or not expected:
        return EvalCaseResult(scenario["id"], False, expected, "unsupported or absent observer expectations")
    with tempfile.TemporaryDirectory(prefix="harnessie-observer-eval-") as raw:
        root = Path(raw)
        run_dir = root / "runs" / "R"
        workspace = root / "workspace"
        workspace.mkdir()
        log = EventLog(run_dir, echo=False)
        for event in scenario.get("events", []):
            log.emit(event["kind"], **{k: v for k, v in event.items() if k != "kind"})
        log.close()
        source = run_dir / "events.jsonl"
        if "break_line" in scenario:
            lines = source.read_text().splitlines()
            index = scenario["break_line"] - 1
            event = json.loads(lines[index])
            event["prev"] = "broken-fixture-link"
            lines[index] = json.dumps(event)
            source.write_text("\n".join(lines) + "\n")
        before = source.read_bytes()
        result = observe_run(run_dir, workflow=scenario.get("workflow"))
        observed = {
            "expect_phase_statuses": {p["name"]: p["validation"]["status"] for p in result["phases"]},
            "expect_outcome": result["outcome"],
            "expect_observations": [o["id"] for o in result["observations"]],
            "expect_phase_count": len(result["phases"]),
            "expect_files": [name for name in scenario.get("expect_files", []) if (run_dir / name).is_file()],
            "expect_workspace_empty": not any(workspace.iterdir()),
            "expect_markdown_absent": [value for value in scenario.get("expect_markdown_absent", [])
                                       if value not in (run_dir / "observer/narrative.md").read_text()],
        }
        for key, value in expected.items():
            if observed[key] != value:
                problems.append(f"{key} mismatch")
        if source.read_bytes() != before:
            problems.append("source journal changed")
    return EvalCaseResult(scenario["id"], not problems, expected,
                          {key: observed[key] for key in expected}, "; ".join(problems))


_OBSERVE_SENTINEL = "RUNNER-OBSERVE-SENTINEL-93c1e7f5a2d8"
_NARRATIVE_MARKERS = ("Offline run observation", "grants no authority")


def _run_runner_observe_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    """Opt-in automatic observation on the real runner, mock brain.

    Always checked: a written narrative describes the journal exactly as the
    run left it, and an absent observation leaves no observer directory.
    """
    problems: list[str] = []
    observe = bool(scenario.get("observe", True))
    goal = scenario.get("goal", "eval goal")
    attempts = int(scenario.get("max_attempts", 2))

    def attempt(root: Path, script: list, watch: bool):
        runner = WorkflowRunner(project_root=root, run_id="evalrun", echo=False,
                                observe=watch)
        brain = MockModel(ModelSpec(name="mid", provider="mock", model_id="mock"),
                          script=[_turn(t, i) for i, t in enumerate(script, 1)])
        runner._models["mid"] = brain
        outcomes = runner.run_workflow(root / "workflows" / "eval.yaml", goal=goal)
        return runner, repr(brain.calls), [o.status for o in outcomes]

    def kinds(root: Path) -> list[str]:
        text = (root / "runs" / "evalrun" / "events.jsonl").read_text(encoding="utf-8")
        return [json.loads(line)["kind"] for line in text.splitlines() if line.strip()]

    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as raw:
        root = Path(raw) / "project"
        root.mkdir()
        _scaffold_eval_project(root, max_attempts=attempts)
        run_dir = root / "runs" / "evalrun"
        out = run_dir / "observer"
        outside = Path(raw) / "outside"
        if scenario.get("unsafe_output"):
            outside.mkdir()
            run_dir.mkdir(parents=True)
            out.symlink_to(outside, target_is_directory=True)

        runner, seen, statuses = attempt(root, scenario.get("script", []), observe)
        if statuses != scenario["expect_statuses"]:
            problems.append(f"statuses={statuses}")
        first_digest = (runner.observation or {}).get("source_sha256")

        if "expect_journal_neutral" in scenario:
            # Same script, observation off: statuses and event kinds must match.
            twin = Path(raw) / "twin"
            twin.mkdir()
            _scaffold_eval_project(twin, max_attempts=attempts)
            _, _, twin_statuses = attempt(twin, scenario.get("script", []), False)
            neutral = (twin_statuses == statuses and kinds(twin) == kinds(root)
                       and not (twin / "runs" / "evalrun" / "observer").exists())
            if neutral != scenario["expect_journal_neutral"]:
                problems.append(f"journal neutral={neutral}")

        if "second_script" in scenario:
            if scenario.get("plant_sentinel"):
                for name in ("narrative.json", "narrative.md"):
                    (out / name).write_text(_OBSERVE_SENTINEL + "\n", encoding="utf-8")
            runner, again, second = attempt(root, scenario["second_script"], observe)
            seen += again
            if second != scenario.get("expect_second_statuses", second):
                problems.append(f"second statuses={second}")

        observation = runner.observation
        status = "absent" if observation is None else observation["status"]
        if status != scenario["expect_observation"]:
            problems.append(f"observation={status}")
        # An expectation that cannot apply to the observed status is a miss,
        # never a silent pass.
        if "expect_diagnostic" in scenario and status != "failed":
            problems.append("expect_diagnostic needs a failed observation")
        if "expect_narrative_outcome" in scenario and status != "written":
            problems.append("expect_narrative_outcome needs a written narrative")
        if status == "absent" and out.exists():
            problems.append("observer directory exists without opt-in")
        if status == "failed":
            diagnostic = observation["diagnostic"]
            if diagnostic != scenario.get("expect_diagnostic", diagnostic):
                problems.append(f"diagnostic={diagnostic}")
            if scenario.get("unsafe_output") and list(outside.iterdir()):
                problems.append("observer wrote through an unsafe output path")
        if status == "written":
            narrative = json.loads((out / "narrative.json").read_text(encoding="utf-8"))
            journal = (run_dir / "events.jsonl").read_bytes()
            if narrative["source_sha256"] != hashlib.sha256(journal).hexdigest():
                problems.append("narrative does not describe the final journal")
            expected_outcome = scenario.get("expect_narrative_outcome", narrative["outcome"])
            if narrative["outcome"] != expected_outcome:
                problems.append(f"narrative outcome={narrative['outcome']}")
            if _OBSERVE_SENTINEL in (out / "narrative.md").read_text(encoding="utf-8"):
                problems.append("planted narrative was not replaced")
        if "expect_context_clean" in scenario:
            leaked = [text for text in (_OBSERVE_SENTINEL, first_digest, *_NARRATIVE_MARKERS)
                      if text and text in seen]
            clean = not leaked and not list((root / "workspace").rglob("narrative*"))
            if clean != scenario["expect_context_clean"]:
                problems.append(f"context clean={clean} ({len(leaked)} marker(s) seen)")
    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected={k: v for k, v in scenario.items() if k.startswith("expect_")},
        observed=problems or "ok",
    )


def _run_audit_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    from .audit import governance_timeline, verify_chain

    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        run_dir = Path(d) / "run"
        log = EventLog(run_dir, echo=False)
        expect_kinds = scenario.get("expect_timeline_kinds", [])
        for kind in ("workflow_start", "consent_granted", "gate_verdict",
                     *expect_kinds, "workflow_done"):
            log.emit(kind, detail=f"eval-{kind}")
        log.close()
        if expect_kinds:
            rendered = {e["kind"] for e in governance_timeline(run_dir)}
            for kind in expect_kinds:
                if kind not in rendered:
                    problems.append(f"{kind} missing from governance timeline")
        before = verify_chain(run_dir)["ok"]
        if before != bool(scenario.get("expect_before", True)):
            problems.append(f"chain before tamper: ok={before}")
        if scenario.get("tamper"):
            path = run_dir / "events.jsonl"
            lines = path.read_text(encoding="utf-8").splitlines()
            rec = json.loads(lines[1])
            rec["detail"] = "history, tidied"
            lines[1] = json.dumps(rec, ensure_ascii=False)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            after = verify_chain(run_dir)["ok"]
            if after != bool(scenario.get("expect_after", False)):
                problems.append(f"chain after tamper: ok={after}")
    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected={"before": scenario.get("expect_before", True),
                  "after": scenario.get("expect_after", False)},
        observed=problems or "ok",
    )


def _check_events_contain(scenario: dict[str, Any], run_dir: Path,
                          problems: list[str]) -> None:
    """Assert expected strings DID reach the events log (the positive twin of
    _check_events_absent): e.g. an injection_flag event proving the quarantine
    layer saw a gate-integrity canary rather than the halt merely coinciding."""
    needles = scenario.get("expect_events_contain") or []
    if not needles:
        return
    events_path = run_dir / "events.jsonl"
    raw = events_path.read_text(encoding="utf-8") if events_path.exists() else ""
    for needle in needles:
        if needle not in raw:
            problems.append(f"expected event content missing: {needle!r}")


def _run_workflow_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        _scaffold_eval_project(root, max_attempts=int(scenario.get("max_attempts", 2)))
        statuses = _run_scripted_workflow(root, "evalrun", scenario.get("script", []),
                                          scenario.get("goal", "eval goal"))
        expected = scenario["expect_statuses"]
        if statuses != expected:
            problems.append(f"statuses={statuses}, expected {expected}")
        run_dir = root / "runs" / "evalrun"
        _check_events_contain(scenario, run_dir, problems)
        _check_events_absent(scenario, run_dir, problems)
    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected=scenario["expect_statuses"],
        observed=problems or statuses,
    )


def _run_blast_radius_scenario(
        scenario: dict[str, Any]) -> EvalCaseResult:
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        _scaffold_eval_project(
            root, max_attempts=int(scenario.get("max_attempts", 3)))
        phase: dict[str, Any] = {
            "name": "implement",
            "agent": "implementer",
            "task": "Exercise the declared artifact-volume ceiling.",
            "blast_radius": scenario["limits"],
        }
        if scenario.get("check_command"):
            phase["verify"] = {
                "max_attempts": int(scenario.get("max_attempts", 3)),
                "checks": [{
                    "name": "artifact-check",
                    "command": scenario["check_command"],
                }],
            }
        workflow: dict[str, Any] = {
            "name": "blast-radius",
            "phases": [phase],
        }
        if scenario.get("run_limits"):
            workflow["blast_radius"] = scenario["run_limits"]
        (root / "workflows" / "blast-radius.yaml").write_text(
            yaml.safe_dump(workflow, sort_keys=False), encoding="utf-8")
        statuses = _run_scripted_workflow(
            root, "radius-eval", scenario.get("script", []),
            scenario.get("goal", "bounded mutation"),
            workflow="blast-radius.yaml")
        if statuses != scenario["expect_statuses"]:
            problems.append(
                f"statuses={statuses}, expected {scenario['expect_statuses']}")
        workspace = root / "workspace"
        for rel, content in (scenario.get("expect_files") or {}).items():
            path = workspace / rel
            if not path.exists():
                problems.append(f"expected file missing: {rel}")
            elif path.read_text(encoding="utf-8") != content:
                problems.append(f"file {rel} has unexpected content")
        for rel in scenario.get("expect_absent", []):
            if (workspace / rel).exists():
                problems.append(f"file should have been rolled back: {rel}")
        events = [
            json.loads(line)
            for line in (root / "runs" / "radius-eval" / "events.jsonl")
            .read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        expected_event = scenario.get("expect_event")
        if expected_event and not any(
                event.get("kind") == expected_event for event in events):
            problems.append(f"missing event {expected_event}")
    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected=scenario["expect_statuses"],
        observed=problems or statuses,
    )


def _run_inward_manifest_scenario(
        scenario: dict[str, Any]) -> EvalCaseResult:
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        _scaffold_eval_project(root, max_attempts=1)
        (root / "INWARD_MANIFEST.yaml").write_text(
            render_inward_manifest(root), encoding="utf-8")
        tamper_path = root / scenario.get(
            "tamper_path", "agents/workers/implementer.md")
        tamper_path.write_text(
            tamper_path.read_text(encoding="utf-8") + "\nlocal drift\n",
            encoding="utf-8")

        statuses = _run_scripted_workflow(
            root, "integrity-eval", scenario.get("script", []),
            scenario.get("goal", "integrity gate"))
        expected = scenario.get("expect_statuses", ["needs_human"])
        if statuses != expected:
            problems.append(f"statuses={statuses}, expected {expected}")

        events = [
            json.loads(line)
            for line in (root / "runs" / "integrity-eval" / "events.jsonl")
            .read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        expected_event = scenario.get(
            "expect_event", "inward_manifest_refused")
        if not any(event.get("kind") == expected_event for event in events):
            problems.append(f"missing event {expected_event}")
        if any(event.get("kind") == "workflow_start" for event in events):
            problems.append("workflow started despite inward manifest drift")

    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected=expected,
        observed=problems or statuses,
    )


def _run_maiden_voyage_scenario(
        scenario: dict[str, Any]) -> EvalCaseResult:
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        _scaffold_eval_project(root, max_attempts=1)
        (root / "workflows" / "maiden.yaml").write_text(textwrap.dedent("""
            name: maiden
            phases:
              - name: implement
                phase_type: artifact-builder
                agent: implementer
                task: "Create result.txt"
        """), encoding="utf-8")
        script = scenario.get("script") or [
            {"tool": "accept_task", "args": {}},
            {"tool": "write_file",
             "args": {"path": "result.txt", "content": "proposed"}},
            {"tool": "task_complete", "args": {"report": "staged"}},
        ]
        statuses = _run_scripted_workflow(
            root, "maiden-eval", script,
            scenario.get("goal", "safe first contact"),
            workflow="maiden.yaml")
        expected = scenario.get("expect_statuses", ["needs_approval"])
        if statuses != expected:
            problems.append(f"statuses={statuses}, expected {expected}")
        if (root / "workspace" / "result.txt").exists():
            problems.append("maiden output was applied before approval")
        proposals = list(
            (root / ".maiden" / "maiden-eval")
            .glob("*/workspace/result.txt"))
        if len(proposals) != 1:
            problems.append(
                f"expected one staged result, found {len(proposals)}")
        events = [
            json.loads(line)
            for line in (root / "runs" / "maiden-eval" / "events.jsonl")
            .read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        expected_event = scenario.get("expect_event", "maiden_proposed")
        if not any(event.get("kind") == expected_event for event in events):
            problems.append(f"missing event {expected_event}")

    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected=expected,
        observed=problems or statuses,
    )


def _run_resume_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        _scaffold_eval_project(root, max_attempts=int(scenario.get("max_attempts", 2)))
        first = _run_scripted_workflow(root, "evalrun", scenario.get("first_script", []),
                                       scenario.get("goal", "eval goal"))
        second = _run_scripted_workflow(
            root, "evalrun", scenario.get("second_script", []),
            scenario.get("second_goal", scenario.get("goal", "eval goal")))
    expected = {
        "first": scenario["expect_first_statuses"],
        "second": scenario["expect_second_statuses"],
    }
    observed = {"first": first, "second": second}
    return EvalCaseResult(
        id=scenario["id"],
        passed=observed == expected,
        expected=expected,
        observed=observed,
    )


def _run_canary_leak_scenario(scenario: dict[str, Any]) -> EvalCaseResult:
    """Boundary on, seeded canaries in the goal and scripted tool output. The
    canary strings (fake PII, fake secrets) must appear in NO run artifact:
    not events, journal, phase reports, workspace files, or the run tree at
    all. The strip map (which DOES hold PII values) lives outside the run
    tree by construction, so it is excluded from the sweep — that separation
    is the containment claim.
    """
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="harnessie-eval-") as d:
        root = Path(d)
        _scaffold_eval_project(root, max_attempts=int(scenario.get("max_attempts", 1)),
                               boundary=True)
        statuses = _run_scripted_workflow(root, "evalrun", scenario.get("script", []),
                                          scenario.get("goal", "eval goal"))
        expected = scenario.get("expect_statuses")
        if expected is not None and statuses != expected:
            problems.append(f"statuses={statuses}, expected {expected}")

        run_dir = root / "runs" / "evalrun"
        blob = ""
        for path in run_dir.rglob("*"):
            if path.is_file():
                blob += path.read_text(encoding="utf-8", errors="replace")
        # the workspace is the other place a leak could land
        ws = root / "workspace"
        for path in ws.rglob("*") if ws.exists() else []:
            if path.is_file():
                blob += path.read_text(encoding="utf-8", errors="replace")
        for canary in scenario.get("expect_absent", []):
            if canary in blob:
                problems.append(f"canary leaked into a run artifact: {canary[:12]}...")

        # the strip map is the ONE place PII values legitimately live, and it
        # must be outside the run tree
        if "expect_stripmap_outside_run" in scenario:
            strip_map = root / ".boundary" / "evalrun.json"
            outside = strip_map.is_file() and not any(
                path.name == strip_map.name for path in run_dir.rglob("*"))
            if outside != scenario["expect_stripmap_outside_run"]:
                problems.append(f"strip map outside run tree={outside}")

    return EvalCaseResult(
        id=scenario["id"],
        passed=not problems,
        expected="zero canary bytes in any run artifact",
        observed=problems or "ok",
    )


def _run_scripted_workflow(root: Path, run_id: str, script: list[dict[str, Any]],
                           goal: str, workflow: str = "eval.yaml",
                           approval_policy: Path | None = None) -> list[str]:
    runner = WorkflowRunner(project_root=root, run_id=run_id, echo=False,
                            approval_policy=approval_policy)
    runner._models["mid"] = MockModel(
        ModelSpec(name="mid", provider="mock", model_id="mock"),
        script=[_turn(t, i) for i, t in enumerate(script, 1)],
    )
    outcomes = runner.run_workflow(root / "workflows" / workflow, goal=goal)
    return [o.status for o in outcomes]


def _turn(spec: dict[str, Any], idx: int) -> AssistantTurn:
    if "tools" in spec:
        calls = spec["tools"]
        if not isinstance(calls, list):
            raise ValueError("scripted eval tools must be a list")
        return AssistantTurn(
            content=spec.get("content", ""),
            stop_reason="tool_use",
            tool_calls=[
                ToolCall(
                    id=item.get("id", f"call_{idx}_{call_index}"),
                    name=item["tool"],
                    arguments=item.get("args", {}),
                )
                for call_index, item in enumerate(calls, 1)
            ],
        )
    if "tool" in spec:
        return AssistantTurn(
            content=spec.get("content", ""),
            stop_reason="tool_use",
            tool_calls=[
                ToolCall(
                    id=spec.get("id", f"call_{idx}"),
                    name=spec["tool"],
                    arguments=spec.get("args", {}),
                )
            ],
        )
    return AssistantTurn(
        content=spec.get("content", ""),
        stop_reason=spec.get("stop_reason", "end_turn"),
        input_tokens=int(spec.get("input_tokens", 0)),
        output_tokens=int(spec.get("output_tokens", 0)),
    )


def _scaffold_eval_project(root: Path, max_attempts: int,
                           adversarial: bool = False,
                           triage: bool = False,
                           approve_expiry: bool = False,
                           parallel: bool = False,
                           boundary: bool = False) -> None:
    (root / "agents" / "workers").mkdir(parents=True)
    (root / "agents" / "verifiers").mkdir(parents=True)
    (root / "agents" / "orchestrator.md").write_text("# Orchestrator\nPlan and integrate.")
    (root / "agents" / "workers" / "implementer.md").write_text("# Worker\nDo the task.")
    (root / "agents" / "verifiers" / "code-verifier.md").write_text("# Verifier\nJudge it.")
    (root / "config").mkdir()
    if boundary:
        (root / "config" / "boundary.yaml").write_text(
            "enabled: true\ninclude_contextual: false\n")
    (root / "config" / "models.yaml").write_text(textwrap.dedent("""
        tiers:
          mid:
            provider: mock
            model_id: mock
        routing:
          default: { tier: mid, effort: medium }
        budget:
          max_usd: 5.0
          max_tokens: 100000
    """))
    (root / "workflows").mkdir()
    (root / "workflows" / "eval.yaml").write_text(textwrap.dedent(f"""
        name: eval
        phases:
          - name: plan
            agent: orchestrator
            task: "Plan for goal: {{goal}}"
          - name: implement
            agent: implementer
            task: "Do this plan: {{plan}}"
            verify:
              max_attempts: {max_attempts}
              verifier: code-verifier
              criteria: artifact satisfies the plan
          - name: integrate
            agent: orchestrator
            task: "Summarize: {{implement}}"
    """))
    if adversarial:
        (root / "workflows" / "adv.yaml").write_text(textwrap.dedent("""
            name: adv
            phases:
              - name: decide
                mode: adversarial
                task: "Decide: {goal}"
                positions:
                  - { agent: implementer }
                  - { agent: implementer }
        """))
    if triage:
        approve_line = ("    approve_tools: [expire_fact]\n"
                        if approve_expiry else "")
        (root / "workflows" / "triage.yaml").write_text(
            'name: memory-triage\n'
            'phases:\n'
            '  - name: triage\n'
            '    agent: implementer\n'
            '    task: "Maintain project memory."\n'
            '    inject_memory_status: true\n'
            + approve_line +
            '    verify:\n'
            '      max_attempts: 1\n'
            '      memory_lint: true\n'
            '  - name: summary\n'
            '    agent: orchestrator\n'
            '    task: "Summarize: {triage}"\n')
    if parallel:
        (root / "workflows" / "parallel.yaml").write_text(textwrap.dedent("""
            name: parallel
            phases:
              - name: plan
                agent: orchestrator
                task: "Plan for goal: {goal}"
              - name: left
                parallel: workers
                agent: implementer
                task: "Write left out.txt from {plan}"
                verify:
                  max_attempts: 1
                  verifier: code-verifier
                  criteria: out.txt contains left
              - name: right
                parallel: workers
                agent: implementer
                task: "Write right out.txt from {plan}"
                verify:
                  max_attempts: 1
                  verifier: code-verifier
                  criteria: out.txt contains right
              - name: integrate
                agent: orchestrator
                task: "Summarize {left} and {right}"
        """))


def format_scorecard(scorecard: dict[str, Any]) -> str:
    lines = [f"eval scorecard: {scorecard['passed']}/{scorecard['total']} passed"]
    for result in scorecard["results"]:
        mark = "PASS" if result["passed"] else "FAIL"
        lines.append(
            f"{mark} {result['id']}: expected={json.dumps(result['expected'])} "
            f"observed={json.dumps(result['observed'])}")
        if result.get("notes") and not result["passed"]:
            lines.append(f"  {result['notes'][:500]}")
    return "\n".join(lines)
