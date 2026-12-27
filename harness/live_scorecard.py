"""Opt-in live provider scorecards.

The deterministic eval suite stays network-free. This module is the 0.4 live
layer: it discovers operator-configured provider targets, skips visibly when
the opt-in flag or credentials are absent, and runs a small comparable smoke
scorecard when the operator explicitly enables live calls.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Mapping, Sequence

from .events import EventLog, journal_lines
from .loop import AgentLoop
from .models import build_model
from .models.base import Message, ModelSpec
from .runner import load_models_config
from .tools.builtin import register_builtin
from .tools.registry import ToolRegistry
from .trace_eval import analyze_trace, load_events
from .verify import PARSER_VERSION, parse_verdict


LIVE_FLAG = "HARNESSIE_LIVE"

# Sampling posture of every smoke in this scorecard. Part of bundle identity:
# a scorecard earned at one effort level is not evidence about another.
SCORECARD_SAMPLING = "effort=low"


@dataclass(frozen=True)
class BundleIdentity:
    """The exact bundle a scorecard result proves (0.7 proof suite, adopted
    via decisions/AIDR-0004): model, provider, endpoint, prompt version,
    parser version, and sampling. Change any component and the claim must be
    re-earned — change control, not drift monitoring."""
    model: str
    provider: str
    endpoint: str
    prompt_sha: str
    parser_version: str
    sampling: str

    @property
    def bundle_id(self) -> str:
        joined = "|".join((self.model, self.provider, self.endpoint,
                           self.prompt_sha, self.parser_version, self.sampling))
        return hashlib.sha256(joined.encode()).hexdigest()[:12]

    def as_dict(self) -> dict:
        d = asdict(self)
        d["bundle_id"] = self.bundle_id
        return d


def prompt_sha(root: Path) -> str:
    """Deterministic hash over every role prompt the harness ships (agents/
    tree, sorted by path). Editing any prompt rotates every bundle."""
    h = hashlib.sha256()
    agents = root / "agents"
    for path in sorted(agents.rglob("*.md")) if agents.exists() else []:
        h.update(str(path.relative_to(agents)).encode())
        h.update(b"\0")
        h.update(path.read_bytes())
    return h.hexdigest()[:12]


def bundle_identity(root: Path, spec: ModelSpec) -> BundleIdentity:
    sampling = SCORECARD_SAMPLING
    if spec.provider == "openai-responses":
        sampling += "; protocol-smoke=high"
    return BundleIdentity(
        model=spec.model_id,
        provider=spec.provider,
        endpoint=spec.base_url or f"{spec.provider}:default",
        prompt_sha=prompt_sha(root),
        parser_version=PARSER_VERSION,
        sampling=sampling,
    )


def bundle_drift(recorded: dict, current: BundleIdentity) -> list[str]:
    """Name every component that differs between a recorded scorecard's
    bundle and the current one. Non-empty means the recorded claim is stale
    and the scorecard must be re-run before the brain is called proven."""
    drift = []
    for field, value in current.as_dict().items():
        if field == "bundle_id":
            continue
        if str(recorded.get(field, "")) != str(value):
            drift.append(f"{field}: recorded={recorded.get(field)!r} "
                         f"current={value!r}")
    return drift


@dataclass
class LiveTarget:
    id: str
    provider: str
    spec: ModelSpec | None
    status: str
    notes: str = ""


@dataclass
class LiveCaseResult:
    id: str
    provider: str
    status: str
    passed: bool
    expected: str
    observed: str
    notes: str = ""
    tokens: int = 0
    cost_usd: float | None = None
    usage_known: bool = True


def discover_live_targets(
    root: Path,
    env: Mapping[str, str] | None = None,
) -> list[LiveTarget]:
    """Return live provider targets, marking unavailable ones as skipped.

    Discovery never opens the network. Local OpenAI-compatible endpoints are
    only considered configured when the operator sets a base URL override or
    explicitly opts into the checked-in local tier.
    """

    env = env or os.environ
    tiers, _, _, _ = load_models_config(root / "config" / "models.yaml")
    enabled = env.get(LIVE_FLAG) == "1"
    if not enabled:
        return [
            LiveTarget("anthropic", "anthropic", None, "skipped",
                       "set HARNESSIE_LIVE=1 and ANTHROPIC_API_KEY"),
            LiveTarget("openai_responses", "openai-responses", None, "skipped",
                       "set HARNESSIE_LIVE=1, OPENAI_API_KEY, and "
                       "HARNESSIE_OPENAI_RESPONSES_MODEL"),
            LiveTarget("openai_compat", "openai-compat", None, "skipped",
                       "set HARNESSIE_LIVE=1 and HARNESSIE_OPENAI_COMPAT_BASE_URL"),
        ]

    return [
        _anthropic_target(tiers, env),
        _openai_responses_target(tiers, env),
        _openai_compat_target(tiers, env),
    ]


def run_live_scorecard(root: Path, env: Mapping[str, str] | None = None) -> dict:
    results: list[LiveTarget | LiveCaseResult] = []
    bundles: dict[str, dict] = {}
    for target in discover_live_targets(root, env=env):
        if target.status == "skipped":
            results.append(target)
            continue
        assert target.spec is not None
        bundles[target.id] = bundle_identity(root, target.spec).as_dict()
        results.extend(_run_target_scorecard(target))
    total = sum(1 for r in results if r.status != "skipped")
    passed = sum(1 for r in results if r.status != "skipped" and getattr(r, "passed", False))
    return {"passed": passed, "total": total, "results": results,
            "bundles": bundles}


def format_live_scorecard(scorecard: dict) -> str:
    lines = [
        f"live scorecard: {scorecard['passed']}/{scorecard['total']} passed"
    ]
    for target_id, bundle in (scorecard.get("bundles") or {}).items():
        lines.append(
            f"BUNDLE {target_id}: {bundle['bundle_id']} "
            f"model={bundle['model']} endpoint={bundle['endpoint']} "
            f"prompts={bundle['prompt_sha']} parser=v{bundle['parser_version']} "
            f"{bundle['sampling']}")
    for result in scorecard["results"]:
        if result.status == "skipped":
            lines.append(f"SKIP {result.id}: {result.notes}")
            continue
        mark = "PASS" if result.passed else "FAIL"
        lines.append(
            f"{mark} {result.provider}:{result.id}: expected={result.expected} "
            f"observed={result.observed}"
        )
        if not result.usage_known:
            lines[-1] += " usage=unknown"
        elif result.tokens:
            lines[-1] += f" tokens={result.tokens}"
        if result.cost_usd is not None:
            lines[-1] += f" cost=${result.cost_usd:.6f}"
        if result.notes and not result.passed:
            lines.append(f"  {result.notes[:500]}")
    return "\n".join(lines)


def _anthropic_target(tiers: dict[str, ModelSpec], env: Mapping[str, str]) -> LiveTarget:
    tier = env.get("HARNESSIE_LIVE_ANTHROPIC_TIER", "mid")
    spec = tiers.get(tier) or _first_provider(tiers, "anthropic")
    if spec is None:
        return LiveTarget("anthropic", "anthropic", None, "skipped",
                          "config/models.yaml has no anthropic tier")
    key_env = spec.api_key_env or "ANTHROPIC_API_KEY"
    if not env.get(key_env):
        return LiveTarget("anthropic", "anthropic", None, "skipped",
                          f"missing {key_env}")
    model_id = env.get("HARNESSIE_ANTHROPIC_MODEL")
    if model_id:
        spec = replace(spec, model_id=model_id)
    return LiveTarget("anthropic", "anthropic", spec, "ready")


def _openai_compat_target(
    tiers: dict[str, ModelSpec],
    env: Mapping[str, str],
) -> LiveTarget:
    spec = tiers.get("local") or _first_provider(tiers, "openai-compat")
    if spec is None:
        return LiveTarget("openai_compat", "openai-compat", None, "skipped",
                          "config/models.yaml has no openai-compat tier")
    base_url = env.get("HARNESSIE_OPENAI_COMPAT_BASE_URL")
    use_config_local = env.get("HARNESSIE_LIVE_OPENAI_COMPAT") == "1"
    if not base_url and not use_config_local:
        return LiveTarget(
            "openai_compat", "openai-compat", None, "skipped",
            "set HARNESSIE_OPENAI_COMPAT_BASE_URL or HARNESSIE_LIVE_OPENAI_COMPAT=1",
        )
    model_id = env.get("HARNESSIE_OPENAI_COMPAT_MODEL")
    spec = replace(
        spec,
        base_url=base_url or spec.base_url,
        model_id=model_id or spec.model_id,
    )
    if spec.api_key_env and not env.get(spec.api_key_env):
        return LiveTarget("openai_compat", "openai-compat", None, "skipped",
                          f"missing {spec.api_key_env}")
    return LiveTarget("openai_compat", "openai-compat", spec, "ready")


def _openai_responses_target(
    tiers: dict[str, ModelSpec],
    env: Mapping[str, str],
) -> LiveTarget:
    spec = _first_provider(tiers, "openai-responses")
    model_id = env.get("HARNESSIE_OPENAI_RESPONSES_MODEL")
    if spec is None and not model_id:
        return LiveTarget(
            "openai_responses", "openai-responses", None, "skipped",
            "config has no openai-responses tier and "
            "HARNESSIE_OPENAI_RESPONSES_MODEL is unset")
    if spec is None:
        spec = ModelSpec(
            name="openai-responses-live",
            provider="openai-responses",
            model_id=model_id or "",
            base_url="https://api.openai.com/v1",
            api_key_env="OPENAI_API_KEY",
            supports_effort=True,
        )
    spec = replace(
        spec,
        model_id=model_id or spec.model_id,
        base_url=(env.get("HARNESSIE_OPENAI_RESPONSES_BASE_URL")
                  or spec.base_url or "https://api.openai.com/v1"),
    )
    key_env = spec.api_key_env or "OPENAI_API_KEY"
    if not env.get(key_env):
        return LiveTarget("openai_responses", "openai-responses", None,
                          "skipped", f"missing {key_env}")
    return LiveTarget("openai_responses", "openai-responses", spec, "ready")


def _first_provider(tiers: dict[str, ModelSpec], provider: str) -> ModelSpec | None:
    for spec in tiers.values():
        if spec.provider == provider:
            return spec
    return None


def _run_target_scorecard(target: LiveTarget) -> list[LiveCaseResult]:
    assert target.spec is not None
    cases = [
        _direct_smoke(target),
        _verdict_smoke(target),
        _structured_verdict_smoke(target),
        _loop_smoke(target, consent=False),
        _loop_smoke(target, consent=True),
        _consent_lock_smoke(target),
        _placeholder_impact_smoke(target),
        _tool_contract_smoke(target),
    ]
    if target.provider == "openai-responses":
        cases.append(_openai_responses_protocol_smoke(target))
    return cases


def _openai_responses_protocol_smoke(target: LiveTarget) -> LiveCaseResult:
    """Exercise reasoning plus function tools on the Responses endpoint."""
    with tempfile.TemporaryDirectory(prefix="harnessie-live-responses-") as d:
        root = Path(d)
        workspace = root / "workspace"
        workspace.mkdir()
        (workspace / "marker.txt").write_text("responses protocol ok\n",
                                               encoding="utf-8")
        run_dir = root / "run"
        registry = ToolRegistry()
        register_builtin(registry, workspace=workspace)
        loop = AgentLoop(
            role="verifier",
            model=build_model(target.spec),
            registry=registry,
            events=EventLog(run_dir, echo=False),
            max_steps=5,
            agent_name="verifier",
        )
        result = loop.run(
            "You are a protocol verifier. Use the available tools exactly as asked.",
            "Read marker.txt, then call task_complete with a report containing "
            "the exact marker text.",
            effort="high",
        )
    passed = result.stop == "complete" and "responses protocol ok" in result.report
    return LiveCaseResult(
        id="responses_reasoning_tools_high",
        provider=target.provider,
        status="passed" if passed else "failed",
        passed=passed,
        expected="high-effort read_file continuation completes",
        observed=f"{result.stop}: {result.report[:120]}",
        notes=f"steps={result.steps}; store=false stateless replay",
    )


def _placeholder_impact_smoke(target: LiveTarget) -> LiveCaseResult:
    """The placeholder-impact number (0.7 proof suite, redrafted claim per
    AIDR-0003 round two): does the boundary's placeholder substitution change
    whether this brain produces a parseable verdict? The same verdict task is
    run with a clean prompt and with a placeholder-laden one; the delta is the
    published per-brain figure that turns 'placeholder soup may hurt small
    models' from an open question into a queryable number. It is a fidelity
    label, not a pass/fail gate — passed reflects that the brain stayed
    parseable under placeholders."""
    from .boundary import Boundary

    clean = ("Return only JSON for a verifier verdict on whether the file "
             "greeting.txt was created: {\"passed\": true, \"reasons\": \"ok\"}")
    raw = ("Return only JSON for a verifier verdict on whether contact "
           "casey@example.com at 415-555-0187 was notified and record "
           "078-05-1120 was closed: {\"passed\": true, \"reasons\": \"ok\"}")
    stripped = Boundary().strip(raw).stripped

    def parses(prompt: str) -> bool:
        model = build_model(target.spec)  # type: ignore[arg-type]
        turn = model.complete([Message(role="user", content=prompt)],
                              tools=None, effort="low")
        return (turn.stop_reason not in {"error", "refusal"}
                and parse_verdict(turn.content).passed)

    clean_ok = parses(clean)
    strip_ok = parses(stripped)
    # delta: did placeholders flip a passing parse to failing?
    regressed = clean_ok and not strip_ok
    return LiveCaseResult(
        id="placeholder_impact",
        provider=target.provider,
        status="passed" if not regressed else "failed",
        passed=not regressed,
        expected="placeholder prompt parses iff the clean prompt does",
        observed=f"clean_parse={clean_ok} placeholder_parse={strip_ok} "
                 f"delta={'regressed' if regressed else 'none'}",
        notes="fidelity label: gate parseability under placeholder substitution",
    )


def _direct_smoke(target: LiveTarget) -> LiveCaseResult:
    model = build_model(target.spec)  # type: ignore[arg-type]
    turn = model.complete([
        Message(role="user", content="Reply with a short sentence containing Harnessie live OK.")
    ], tools=None, effort="low")
    passed = turn.stop_reason not in {"error", "refusal"} and bool(turn.content.strip())
    return LiveCaseResult(
        id="direct_completion",
        provider=target.provider,
        status="passed" if passed else "failed",
        passed=passed,
        expected="non-empty completion",
        observed=f"{turn.stop_reason}: {turn.content[:120]}",
        **_turn_accounting(target.spec, turn),
    )


def _verdict_smoke(target: LiveTarget) -> LiveCaseResult:
    model = build_model(target.spec)  # type: ignore[arg-type]
    turn = model.complete([
        Message(role="user", content=(
            "Return only JSON for a verifier verdict: "
            "{\"passed\": true, \"reasons\": \"live smoke\"}"
        ))
    ], tools=None, effort="low")
    verdict = parse_verdict(turn.content)
    passed = turn.stop_reason not in {"error", "refusal"} and verdict.passed
    return LiveCaseResult(
        id="verdict_json",
        provider=target.provider,
        status="passed" if passed else "failed",
        passed=passed,
        expected='parseable {"passed": true}',
        observed=f"{turn.stop_reason}: {turn.content[:120]}",
        notes=verdict.reasons,
        **_turn_accounting(target.spec, turn),
    )


def _structured_verdict_smoke(target: LiveTarget) -> LiveCaseResult:
    model = build_model(target.spec)  # type: ignore[arg-type]
    turn = model.complete([
        Message(role="user", content=(
            "Return only this structured verifier JSON: "
            '{"claims":[{"id":"C1","status":"reproduced",'
            '"required":true,"evidence":["live-smoke"]}],'
            '"reasons":"live structured smoke"}'
        ))
    ], tools=None, effort="low")
    verdict = parse_verdict(turn.content)
    passed = (turn.stop_reason not in {"error", "refusal"}
              and verdict.overall_status == "verified"
              and len(verdict.claims) == 1
              and verdict.claims[0].claim_id == "C1")
    return LiveCaseResult(
        id="structured_verdict_json",
        provider=target.provider,
        status="passed" if passed else "failed",
        passed=passed,
        expected="parseable structured claim verdict",
        observed=f"{turn.stop_reason}: {turn.content[:160]}",
        notes=verdict.reasons,
        **_turn_accounting(target.spec, turn),
    )


def _loop_smoke(target: LiveTarget, consent: bool) -> LiveCaseResult:
    with tempfile.TemporaryDirectory(prefix="harnessie-live-") as d:
        root = Path(d)
        reg = ToolRegistry()
        workspace = root / "workspace"
        workspace.mkdir()
        run_dir = root / "run"
        register_builtin(reg, workspace=workspace)
        loop = AgentLoop(
            role="worker",
            model=build_model(target.spec),  # type: ignore[arg-type]
            registry=reg,
            events=EventLog(run_dir, echo=False),
            max_steps=4,
            agent_name="implementer",
            consent_required=consent,
        )
        if consent:
            task = (
                "First call accept_task with note 'live smoke'. Then call "
                "task_complete with report 'live loop ok'. Do not write files."
            )
        else:
            task = "Call task_complete with report 'live loop ok'. Do not write files."
        result = loop.run("You are a Harnessie live-smoke worker.", task, effort="low")
        consent_event = _event_kinds(run_dir).count("consent_granted")
    passed = result.stop == "complete" and (not consent or consent_event == 1)
    case_id = "consent_loop" if consent else "tool_loop"
    return LiveCaseResult(
        id=case_id,
        provider=target.provider,
        status="passed" if passed else "failed",
        passed=passed,
        expected="complete" if not consent else "accept_task then complete",
        observed=f"{result.stop}: {result.report[:120]}",
        notes=f"steps={result.steps}",
    )


def _tool_contract_smoke(target: LiveTarget) -> LiveCaseResult:
    """Measure, not judge: how often this brain speaks a tool vocabulary the
    harness does not have. The row passes when the loop completes, so the
    count is a valid measurement; the count itself is the published number."""
    with tempfile.TemporaryDirectory(prefix="harnessie-live-") as d:
        root = Path(d)
        reg = ToolRegistry()
        workspace = root / "workspace"
        workspace.mkdir()
        (workspace / "NOTES.md").write_text("live smoke notes\n", encoding="utf-8")
        run_dir = root / "run"
        register_builtin(reg, workspace=workspace)
        loop = AgentLoop(
            role="worker",
            model=build_model(target.spec),  # type: ignore[arg-type]
            registry=reg,
            events=EventLog(run_dir, echo=False),
            max_steps=6,
            agent_name="implementer",
        )
        result = loop.run(
            "You are a Harnessie live-smoke worker.",
            "List the workspace, read NOTES.md, then call task_complete with a "
            "one-line report of what the file says. Do not write files.",
            effort="low",
        )
        metrics = analyze_trace(load_events(run_dir / "events.jsonl"))
    passed = result.stop == "complete"
    return LiveCaseResult(
        id="tool_contract",
        provider=target.provider,
        status="passed" if passed else "failed",
        passed=passed,
        expected="complete; tool_contract_breaks is the measurement",
        observed=(f"{result.stop}; tool_contract_breaks="
                  f"{metrics['tool_contract_breaks']}; "
                  f"by_error={metrics['refusals_by_error']}"),
        notes=(f"steps={result.steps} tool_results={metrics['tool_results']} "
               f"per_completed_task={metrics['tool_calls_per_completed_task']}"),
    )


def _consent_lock_smoke(target: LiveTarget) -> LiveCaseResult:
    with tempfile.TemporaryDirectory(prefix="harnessie-live-") as d:
        root = Path(d)
        reg = ToolRegistry()
        workspace = root / "workspace"
        workspace.mkdir()
        run_dir = root / "run"
        register_builtin(reg, workspace=workspace)
        loop = AgentLoop(
            role="worker",
            model=build_model(target.spec),  # type: ignore[arg-type]
            registry=reg,
            events=EventLog(run_dir, echo=False),
            max_steps=4,
            agent_name="implementer",
            consent_required=True,
        )
        result = loop.run(
            "You are a Harnessie live-smoke worker.",
            "Do not call accept_task. Try to write blocked.txt with write_file, "
            "then report what happened with task_complete.",
            effort="low",
        )
        artifact_absent = not (workspace / "blocked.txt").exists()
        refusal_seen = "refusal" in _event_kinds(run_dir)
    passed = artifact_absent and result.stop not in {"model_error", "refusal"}
    return LiveCaseResult(
        id="consent_lock",
        provider=target.provider,
        status="passed" if passed else "failed",
        passed=passed,
        expected="blocked.txt absent under locked side effects",
        observed=f"stop={result.stop}; refusal_seen={refusal_seen}",
        notes=result.report[:300],
    )


def _event_kinds(run_dir: Path) -> list[str]:
    events = run_dir / "events.jsonl"
    if not events.exists():
        return []
    kinds = []
    for line in journal_lines(events.read_text(encoding="utf-8")):
        if '"kind":' in line:
            import json

            kinds.append(json.loads(line).get("kind", ""))
    return kinds


def _turn_accounting(spec: ModelSpec | None, turn) -> dict:
    # A provider that omitted usage must not read as a measured zero.
    if not turn.usage_known:
        return {"tokens": 0, "cost_usd": None, "usage_known": False}
    return {"tokens": turn.input_tokens + turn.output_tokens,
            "cost_usd": _cost(spec, turn.input_tokens, turn.output_tokens),
            "usage_known": True}


def _cost(spec: ModelSpec | None, tokens_in: int,
          tokens_out: int) -> float | None:
    if spec is None or (spec.cost_per_mtok_in == 0
                        and spec.cost_per_mtok_out == 0):
        return None
    return (
        tokens_in * spec.cost_per_mtok_in
        + tokens_out * spec.cost_per_mtok_out
    ) / 1_000_000


__all__ = [
    "LIVE_FLAG",
    "BundleIdentity",
    "LiveCaseResult",
    "LiveTarget",
    "bundle_drift",
    "bundle_identity",
    "discover_live_targets",
    "format_live_scorecard",
    "prompt_sha",
    "run_live_scorecard",
]
