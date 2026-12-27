"""WorkflowRunner: executes a workflows/*.yaml definition phase by phase.

A workflow is a declared sequence of phases. Each phase names a role prompt,
a task template, a task_class (which the Router maps to model tier + effort),
optional deterministic checks, and an optional verifier agent. Worker phases
run inside the VerificationGate; nothing advances on an unverified result.

Phase results are journaled (state.py); re-running a crashed run skips
completed phases. Prior phase reports are available to later phases via
{phase_name} placeholders in task templates.
"""

from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import yaml

from .adversarial import (PositionRecord, assemble_record, converged,
                          lint_record, lint_record_file,
                          parse_objection_response, parse_stance, stood_down,
                          write_position_sidecar)
from .approval import ApprovalPolicy, tty_approval
from .blast_radius import (
    BlastRadiusConfigError,
    BlastRadiusLimits,
    PhaseBlastRadius,
    RunBlastRadius,
    parse_limits,
)
from .boundary import Boundary, RehydrationGrants, SecretEgressHalt, StripMap
from .cascade import (CascadePolicy, SIDEWAYS_REASONS, load_cascade_config,
                      validate_against_tiers)
from .events import EventLog, journal_lines
from .identity import harness_identity
from .inward_manifest import verify_inward_manifest
from .loop import AgentLoop, LoopResult
from .maiden import (
    MaidenConfigError,
    approved_fingerprints,
    clone_workspace,
    manifest_changes,
    path_entry,
    phase_fingerprint,
    proposal_paths,
    text_sha256,
    workspace_manifest,
    workspace_sha256,
    write_proposal,
)
from . import observer
from .memory import ProjectMemory, ProofStore
from .models import build_model
from .models.base import EFFORT_LEVELS, ModelSpec
from .ownership import OwnershipLedger
from .plugins import (AdmittedPlugin, plugin_receipts, register_plugins,
                      verify_resume_plugins)
from .write_safety import WriteDeclarationError, parallel_write_conflicts
from .quarantine import guard_result
from .roles import RoleLibrary
from .accounting import replay_accounting
from .routing import Budget, Route, Router, VALID_TIERS
from .schema import (ConfigurationError, read_document,
                     workflow_cross_checks)
from .state import RunState, canonical_sha256, new_run_id
from .tools.builtin import register_builtin
from .tools.registry import ToolRegistry
from .verify import Check, GateResult, VerificationGate
from .trust_manifest import sha256_file


def _escalation_reason(verdict) -> str:
    """Mechanical map from a failing gate verdict to a cascade reason.
    Refusals and availability failures move sideways (same tier, different
    provider), never automatically up — up-tiering on refusal is a
    containment leak, and a provider outage says nothing about task
    difficulty. Everything else is a gate failure."""
    if "loop stopped: refusal" in verdict.reasons:
        return "refusal"
    if "loop stopped: model_error" in verdict.reasons:
        return "availability"
    return "gate_fail"


def _climb_cost_estimate(spec: ModelSpec) -> float:
    """Worst-case dollars for one maximal model turn at a tier: max_tokens
    charged at both the input and output rate. The climb-admission floor
    behind the escalation-headroom refusal, adopted via decisions/AIDR-0005:
    per-turn ceiling enforcement bounds any run's overspend to one maximal
    in-flight turn, and this floor guarantees an admitted climb's worst first
    turn fits inside the ceiling (invariant proven by
    test_escalated_run_never_exceeds_ceiling_plus_one_turn). Stated limit:
    the proxy is max_tokens at both rates, so a prompt larger than max_tokens
    can exceed the input half — an admission-precision limit, not an
    enforcement hole. Zero-cost tiers estimate zero and always clear."""
    return spec.max_tokens * (spec.cost_per_mtok_in
                              + spec.cost_per_mtok_out) / 1_000_000


def load_models_config(
    path: Path,
) -> tuple[dict[str, ModelSpec], dict, dict, dict[str, list[ModelSpec]]]:
    cfg = read_document(path, "models")
    tiers: dict[str, ModelSpec] = {}
    fallbacks: dict[str, list[ModelSpec]] = {}
    for name, spec in cfg.get("tiers", {}).items():
        spec = dict(spec)
        alt_rows = spec.pop("fallbacks", None) or []
        tiers[name] = ModelSpec(name=name, **spec)
        # A fallback inherits every field of its tier's primary and overrides
        # what it names (usually just model_id, sometimes base_url/provider):
        # a sideways move is the same tier contract on a different brain.
        fallbacks[name] = [
            ModelSpec(**{**spec, **dict(row), "name": f"{name}~alt{i + 1}"})
            for i, row in enumerate(alt_rows)
        ]
    routing = cfg.get("routing", {})
    _validate_models_config(path, tiers, routing, cfg.get("budget", {}))
    return tiers, routing, cfg.get("budget", {}), fallbacks


def _validate_models_config(
    path: Path,
    tiers: dict[str, ModelSpec],
    routing: dict,
    budget_cfg: dict,
) -> None:
    if not tiers:
        raise ValueError(f"{path}: at least one model tier is required")
    bad_tiers = set(tiers) - set(VALID_TIERS)
    if bad_tiers:
        raise ValueError(f"{path}: unknown tier names: {sorted(bad_tiers)}")
    for task_class, row in routing.items():
        tier = row.get("tier")
        effort = row.get("effort")
        if tier not in tiers:
            raise ValueError(
                f"{path}: routing.{task_class}.tier={tier!r} is not configured")
        if effort not in EFFORT_LEVELS:
            raise ValueError(
                f"{path}: routing.{task_class}.effort={effort!r} is invalid")
    if budget_cfg and not all(
            _finite_number(budget_cfg.get(key)) and budget_cfg[key] > 0
            for key in ("max_usd", "max_tokens")):
        raise ValueError(f"{path}: budget ceilings must be finite and positive")
    for spec in tiers.values():
        if not all(_finite_number(rate) and rate >= 0
                   for rate in (spec.cost_per_mtok_in, spec.cost_per_mtok_out)):
            raise ValueError(
                f"{path}: tiers.{spec.name} rates must be finite and non-negative")


def _finite_number(value) -> bool:
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value))


@dataclass
class PhaseOutcome:
    phase: str
    status: str  # passed | needs_human | needs_arbitration | needs_approval | skipped_resume
    report: str
    spent_usd: float = 0.0
    spent_tokens: int = 0
    halt_reason: str | None = None

HALT_STATUSES = ("needs_human", "needs_arbitration", "needs_approval")

# Version of the acceptance binding journaled with every phase result. A
# passed result reused on resume must carry this exact version and the
# manifest of the files that phase produced.
RESUME_BINDING_VERSION = 2
RESUME_DRIFT_FIELDS = (
    ("goal", "goal_changed"),
    ("workflow", "workflow_changed"),
    ("phase", "phase_contract_changed"),
    ("upstream", "upstream_contract_changed"),
    ("inputs", "inputs_changed"),
)


class WorkflowRunner:
    def __init__(self, project_root: Path, models_config: Path | None = None,
                 run_id: str | None = None, echo: bool = True,
                 approval_policy: Path | None = None,
                 interactive_approvals: bool = False,
                 plugins: tuple[AdmittedPlugin, ...] = (),
                 observe: bool = False) -> None:
        self.root = project_root.resolve()
        # Opt-in automatic observation (off by default). `observation` holds
        # the last attempt's record; it is never an event and never an input.
        self.observe = bool(observe)
        self.observation: dict | None = None
        tiers, routing_table, budget_cfg, fallbacks = load_models_config(
            models_config or self.root / "config" / "models.yaml")
        self.router = Router(tiers=tiers, table=routing_table,
                             fallbacks=fallbacks)
        # Cascade policies (0.7, adopted via decisions/AIDR-0004): opt-in per
        # phase; a policy naming an unconfigured tier refuses at startup.
        self.cascade = load_cascade_config(self.root / "config" / "cascade.yaml")
        validate_against_tiers(self.cascade, tiers)
        self.budget = Budget(**budget_cfg)
        self.run_id = run_id or new_run_id()
        self.run_dir = self.root / "runs" / self.run_id
        self.plugins = tuple(plugins)
        resuming = (self.run_dir / "events.jsonl").exists()
        if resuming:
            verify_resume_plugins(self.run_dir / "events.jsonl", self.plugins)
            # Cumulative spend carries across resumes; only the ceilings come
            # from current config, and the replay records which ones applied.
            journal_text = (self.run_dir / "events.jsonl").read_text(encoding="utf-8")
            journal = [line for line in journal_lines(journal_text) if line.strip()]
            replayed_usd, replayed_tokens = replay_accounting(journal)
            self.budget.add_spend(replayed_usd, replayed_tokens)
        self.events = EventLog(self.run_dir, echo=echo)
        if resuming:
            self.events.emit("budget_replayed", spent_usd=self.budget.spent_usd,
                             spent_tokens=self.budget.spent_tokens,
                             max_usd=self.budget.max_usd,
                             max_tokens=self.budget.max_tokens)
        self.budget.recorder = partial(self.events.emit, "budget_charge")
        if not resuming:
            self.events.emit(
                "plugin_set_admitted",
                plugins=plugin_receipts(self.plugins),
                mechanism="harnessie.tools.v1",
                trust="operator-trusted-in-process",
            )
        self.state = RunState.open(self.run_dir)
        # Containment boundary (0.7): opt-in via config/boundary.yaml. Off by
        # default, so a project that does not enable it runs byte-identically
        # to 0.6. When on, PII is stripped and secrets halt at every egress.
        # After state so a resume can require an existing strip map.
        self.boundary, self.strip_map, self.rehydration_grants = \
            self._load_boundary()
        self.memory = ProjectMemory(self.root / "memory")
        self.proofs = ProofStore(self.run_dir)
        self.roles = RoleLibrary.load(self.root / "agents")
        self.registry = ToolRegistry()
        # Run records are hidden from every child command: journals, decisions,
        # proofs and observer narratives must not be pulled into agent context.
        # With the boundary on, so is the strip map, which pairs each
        # placeholder with the personal data it replaced.
        self._unreadable_paths: tuple[Path, ...] = (self.root / "runs",)
        if self.boundary is not None:
            (self.root / ".boundary").mkdir(exist_ok=True)
            self._unreadable_paths += (self.root / ".boundary",)
        self.approval_policy = (ApprovalPolicy.load(approval_policy)
                                if approval_policy else None)
        self.interactive_approvals = interactive_approvals
        # The ownership ledger lives at the project root — outside the
        # workspace jail — so no agent can edit its own permissions.
        self.ledger = OwnershipLedger.load(self.root / "OWNERSHIP.yaml")
        register_builtin(self.registry, workspace=self.root / "workspace",
                         ledger=self.ledger, events=self.events,
                         memory=self.memory,
                         provenance=f"run {self.run_id}",
                         unreadable_paths=self._unreadable_paths)
        register_plugins(self.registry, self.plugins)
        (self.root / "workspace").mkdir(exist_ok=True)
        self._models: dict[str, object] = {}   # tier name -> ModelInterface cache
        self._manifest_cache: dict[str, tuple[tuple, str]] = {}

    # -- model plumbing ------------------------------------------------------

    def _loop_for(self, role_kind: str, route: Route, max_steps: int = 40,
                  deny_tools: frozenset[str] = frozenset(),
                  allow_network: bool = False, agent_name: str = "",
                  consent_required: bool = False,
                  registry: ToolRegistry | None = None,
                  budget: Budget | None = None) -> AgentLoop:
        spec = self.router.spec_for(route)
        if spec.name not in self._models:
            self._models[spec.name] = build_model(spec)
        # One adapter per loop: parallel phases on the same tier must never
        # share conversation replay state (stateless adapters return self).
        model = self._models[spec.name].for_conversation()
        return AgentLoop(role=role_kind, model=model,
                         registry=registry or self.registry, events=self.events,
                         budget=budget or self.budget, max_steps=max_steps,
                         deny_tools=deny_tools, allow_network=allow_network,
                         agent_name=agent_name, consent_required=consent_required,
                         boundary=self.boundary, strip_map=self.strip_map)

    def _run_role(self, agent_name: str, task: str, route: Route,
                  extra_context: str = "", max_steps: int = 40,
                  deny_tools: frozenset[str] = frozenset(),
                  allow_network: bool = False,
                  consent_required: bool = False,
                  registry: ToolRegistry | None = None,
                  budget: Budget | None = None) -> LoopResult:
        role = self.roles.get(agent_name)
        loop = self._loop_for(role.kind, route, max_steps=max_steps,
                              deny_tools=deny_tools, allow_network=allow_network,
                              agent_name=agent_name,
                              consent_required=consent_required,
                              registry=registry,
                              budget=budget)
        # Memory index goes to orchestrator phases only; workers and verifiers
        # get exactly what their task packet names (context hygiene).
        memory_index = (self.memory.context_block()
                        if role.kind == "orchestrator" else "")
        system = role.system_prompt(memory_index=memory_index,
                                    extra_context=extra_context)
        self.events.emit("role_start", agent=agent_name, role_kind=role.kind,
                         route={"tier": route.tier, "effort": route.effort})
        result = loop.run(system, task, effort=route.effort)
        spec = self.router.spec_for(route)
        self.events.emit("routing_trace", agent=agent_name, tier=route.tier,
                         effort=route.effort, alt=route.alt,
                         model=spec.model_id, provider=spec.provider,
                         outcome=result.stop)
        return result

    # -- workflow execution --------------------------------------------------

    def run_workflow(self, workflow_path: Path, goal: str = "") -> list[PhaseOutcome]:
        outcomes = self._run_workflow(workflow_path, goal)
        # Observation hangs off the call, not off any one exit, so completion
        # and every halt are covered. An exception propagates unobserved.
        if self.observe:
            self.observation = self._observe()
        return outcomes

    def _observe(self) -> dict:
        """Derive the offline narrative from this run's own journal.

        Model-free and outside every agent context. It appends no event, so
        the narrative's source digest is the journal as the run left it. It
        never raises: failure is a stable code and the run result stands.
        """
        try:
            result = observer.observe_run(self.run_dir)
            if not result["chain"]["ok"]:
                return {"status": "failed",
                        "diagnostic": str(result["chain"]["diagnostic"])}
            return {"status": "written", "outcome": str(result["outcome"]),
                    "source_sha256": str(result["source_sha256"]),
                    "path": f"runs/{self.run_id}/observer/narrative.md"}
        except observer.ObserverError as exc:
            return {"status": "failed", "diagnostic": exc.code}
        except Exception:
            # No exception text: it could carry journal or path content.
            return {"status": "failed", "diagnostic": "observer_error"}

    def _run_workflow(self, workflow_path: Path, goal: str = "") -> list[PhaseOutcome]:
        try:
            wf = read_document(workflow_path, "workflow")
            cross_problems = workflow_cross_checks(
                wf, workflow_path,
                tiers=set(self.router.tiers),
                policies=set(self.cascade.policies),
                roles=set(self.roles.roles),
            )
            if cross_problems:
                raise ConfigurationError(cross_problems)
        except ConfigurationError as exc:
            detail = f"invalid workflow configuration: {exc}"
            self.events.emit("workflow_config_invalid", detail=str(exc))
            return [PhaseOutcome("(workflow)", "needs_human", detail)]
        integrity_outcome = self._check_inward_manifest()
        if integrity_outcome is not None:
            return [integrity_outcome]
        try:
            self._configure_maiden_voyages(wf)
        except MaidenConfigError as exc:
            self.events.emit("maiden_config_invalid", detail=str(exc))
            return [PhaseOutcome(
                "(workflow)", "needs_human",
                f"invalid maiden-voyage configuration: {exc}")]
        try:
            self._configure_blast_radius(wf)
        except BlastRadiusConfigError as exc:
            detail = f"invalid blast_radius configuration: {exc}"
            self.events.emit("blast_radius_config_invalid", detail=str(exc))
            return [PhaseOutcome("(workflow)", "needs_human", detail)]
        try:
            workflow_ref = str(workflow_path.resolve().relative_to(self.root))
        except ValueError:
            workflow_ref = str(workflow_path)
        self._workflow_ref = workflow_ref
        self._workflow_sha256 = sha256_file(workflow_path)
        # Contain the goal before it is emitted or substituted anywhere: it is
        # the first egress surface, inherited by every phase task. With the
        # boundary off this is a no-op; a secret in the goal halts the whole
        # run before workflow_start is even logged.
        if self.boundary is not None and self.strip_map is not None:
            try:
                result = self.boundary.guard_egress(goal, self.strip_map.mapping)
            except SecretEgressHalt as halt:
                self.events.emit("secret_egress_halt", run_id=self.run_id,
                                 phase="(goal)", kinds=sorted(set(halt.kinds)))
                self._persist_strip_map()
                return [PhaseOutcome("(goal)", "needs_human", str(halt))]
            self.strip_map.mapping = result.mapping
            goal = result.stripped
        self._workflow_doc = wf
        # Resume reuses a recorded acceptance only under the contract it was
        # verified against; drift refuses the whole resume before any phase
        # runs, so no side effect is silently re-executed or built upon.
        refusal = self._validate_resume(wf.get("phases", []), goal)
        if refusal is not None:
            self._persist_strip_map()
            return [refusal]
        self.events.emit("workflow_start", name=wf.get("name"), run_id=self.run_id,
                         goal=goal, workflow=workflow_ref,
                         workflow_sha256=self._workflow_sha256)
        # Every result names the harness it came from, beside the brain the
        # routing trace names: version, pinned inputs, and the tool surface
        # (plugins included) that this run's agents were offered.
        self.events.emit("harness_identity",
                         **harness_identity(self.root, self.registry))
        outcomes: list[PhaseOutcome] = []
        reports: dict[str, str] = {"goal": goal}

        phases = wf.get("phases", [])
        handled_parallel: set[str] = set()
        for idx, phase in enumerate(phases):
            name = phase["name"]
            if name in handled_parallel:
                continue
            if self.state.has(f"phase:{name}"):
                prior = self.state.result(f"phase:{name}")
                # Resume skips ONLY verified successes. A journaled needs_human
                # phase re-runs; silently skipping it would let later phases
                # build on unverified work, the exact thing the gate halts for.
                if prior.get("status") == "passed":
                    reports[name] = prior.get("report", "")
                    outcomes.append(PhaseOutcome(name, "skipped_resume",
                                                 reports[name]))
                    continue

            if phase.get("parallel"):
                group = []
                label = phase.get("parallel")
                for candidate in phases[idx:]:
                    if candidate.get("parallel") != label:
                        break
                    group.append(candidate)
                handled_parallel.update(p["name"] for p in group)
                bindings = {
                    p["name"]: self._phase_binding(phases, idx + offset, goal,
                                                   reports)
                    for offset, p in enumerate(group)}
                before = self._snapshot()
                group_outcomes = self._run_parallel_group(group, reports)
                changes = self._changes_since(before)
                for outcome in group_outcomes:
                    # A reused acceptance keeps its original journal record.
                    if outcome.status != "skipped_resume":
                        # Each sibling writes only its own .phases/<name>/.
                        prefix = f".phases/{outcome.phase}/"
                        outputs = (None if changes is None else {
                            rel: entry for rel, entry in changes.items()
                            if rel.startswith(prefix)})
                        self.state.record(
                            f"phase:{outcome.phase}",
                            self._phase_record(outcome,
                                               bindings[outcome.phase],
                                               outputs))
                    reports[outcome.phase] = outcome.report
                    outcomes.append(outcome)
                if any(o.status in HALT_STATUSES for o in group_outcomes):
                    break
                continue

            # Placeholder substitution by literal replace, not str.format —
            # phase reports routinely contain braces (JSON, code) that would
            # blow up format parsing.
            phase_start_usd = self.budget.spent_usd
            phase_start_tokens = self.budget.spent_tokens
            binding = self._phase_binding(phases, idx, goal, reports)
            self.events.emit("phase_start", phase=name,
                             spent_usd=round(phase_start_usd, 4),
                             spent_tokens=phase_start_tokens)
            task = phase["task"]
            for key, value in reports.items():
                text = str(value)
                if key != "goal":
                    # Prior-phase reports are prior-model output: untrusted
                    # ingress, exactly like a read_file result. Fence flagged
                    # content as data-not-instructions before it lands in this
                    # phase's task. The goal is the operator's own instruction
                    # and is never fenced.
                    text, flags = guard_result(text, source=f"phase:{key}")
                    if flags:
                        self.events.emit("injection_flag", phase=name,
                                         source=f"phase:{key}", flags=flags)
                task = task.replace("{" + key + "}", text)
            if phase.get("inject_memory_status"):
                # Harness-prepared digest: memory and prior-run state live
                # outside the workspace jail, so the harness injects a
                # deterministic snapshot instead of widening any read surface.
                task = task.rstrip() + "\n\n" + self._memory_status_block()

            before = self._snapshot()
            if phase.get("mode") == "adversarial":
                outcome = self._run_adversarial_phase(name, phase, task)
                self._stamp_phase_cost(outcome, phase_start_usd,
                                       phase_start_tokens)
                self.state.record(f"phase:{name}", self._phase_record(
                    outcome, binding, self._changes_since(before)))
                reports[name] = outcome.report
                outcomes.append(outcome)
                self.events.emit("phase_done", phase=name, status=outcome.status,
                                 spent_usd=round(self.budget.spent_usd, 4),
                                 spent_tokens=self.budget.spent_tokens,
                                 phase_spent_usd=outcome.spent_usd,
                                 phase_spent_tokens=outcome.spent_tokens)
                if outcome.status in HALT_STATUSES:
                    break
                continue

            workspace = self.root / "workspace"
            fingerprint = self._maiden_fingerprints.get(name)
            if fingerprint and fingerprint not in self._approved_maiden:
                outcome = self._run_maiden_phase(
                    phase, task, workspace, fingerprint)
            else:
                outcome = self._execute_standard_phase(
                    phase, task, workspace=workspace, registry=self.registry,
                    blast_radius=self._phase_blast_radius(phase, workspace))

            self._stamp_phase_cost(outcome, phase_start_usd, phase_start_tokens)
            self.state.record(f"phase:{name}", self._phase_record(
                outcome, binding, self._changes_since(before)))
            reports[name] = outcome.report
            outcomes.append(outcome)
            self.events.emit("phase_done", phase=name, status=outcome.status,
                             spent_usd=round(self.budget.spent_usd, 4),
                             spent_tokens=self.budget.spent_tokens,
                             phase_spent_usd=outcome.spent_usd,
                             phase_spent_tokens=outcome.spent_tokens,
                             **({"halt_reason": outcome.halt_reason} if outcome.halt_reason else {}))
            if outcome.status in HALT_STATUSES:
                break   # fail closed: later phases would build on unverified work

        self._persist_strip_map()
        self.events.emit("workflow_done", run_id=self.run_id,
                         statuses={o.phase: o.status for o in outcomes},
                         spent_usd=round(self.budget.spent_usd, 4),
                         proofs=self.proofs.listing())
        return outcomes

    # -- resume binding --------------------------------------------------------

    def _phase_binding(self, phases: list[dict], idx: int, goal: str,
                       reports: dict[str, str]) -> dict:
        """What a phase's acceptance is bound to: the goal, the workflow
        header, this phase's normalized contract plus its role prompts, the
        ordered contracts before it, and the upstream reports its task
        template consumes. Siblings in its parallel group are excluded from
        upstream and inputs because a group runs on one shared snapshot."""
        phase = phases[idx]
        template = str(phase.get("task", ""))
        siblings = self._parallel_siblings(phases, idx)
        roles = {}
        for role_name in [phase.get("agent", "orchestrator"),
                          (phase.get("verify") or {}).get("verifier"),
                          *[p.get("agent", "implementer")
                            for p in phase.get("positions", []) or []]]:
            if role_name and role_name in self.roles.roles:
                roles[role_name] = text_sha256(self.roles.get(role_name).prompt)
        return {
            "version": RESUME_BINDING_VERSION,
            "goal": text_sha256(goal),
            "workflow": canonical_sha256(
                {k: v for k, v in self._workflow_doc.items() if k != "phases"}),
            "phase": canonical_sha256({"contract": phase, "roles": roles}),
            "upstream": canonical_sha256(
                [canonical_sha256(p) for p in phases[:idx]
                 if p.get("name") not in siblings]),
            "inputs": {
                key: text_sha256(str(value))
                for key, value in sorted(reports.items())
                if key != "goal" and key not in siblings
                and "{" + key + "}" in template},
        }

    @staticmethod
    def _parallel_siblings(phases: list[dict], idx: int) -> set[str]:
        label = phases[idx].get("parallel")
        if not label:
            return set()
        start = idx
        while start > 0 and phases[start - 1].get("parallel") == label:
            start -= 1
        end = idx
        while end + 1 < len(phases) and phases[end + 1].get("parallel") == label:
            end += 1
        return {p["name"] for p in phases[start:end + 1]} - {phases[idx]["name"]}

    def _snapshot(self) -> dict[str, str] | None:
        try:
            return workspace_manifest(self.root / "workspace",
                                      self._manifest_cache)
        except OSError:
            return None

    def _changes_since(self, before: dict[str, str] | None
                       ) -> dict[str, str] | None:
        """The files a phase produced, changed or removed: the difference
        between snapshots around it. Unknown (None) when either failed."""
        after = self._snapshot()
        if before is None or after is None:
            return None
        return manifest_changes(before, after)

    def _phase_record(self, outcome: PhaseOutcome, binding: dict,
                      outputs: dict[str, str] | None) -> dict:
        return {"status": outcome.status, "report": outcome.report,
                "binding": binding, "outputs": outputs}

    def _validate_resume(self, phases: list[dict],
                         goal: str) -> PhaseOutcome | None:
        """Check every reused acceptance before anything runs. Contract
        drift refuses first; then each journaled output must still hold the
        bytes its last toucher left (see _expected_outputs). Files no
        journaled phase touched are not bound, so operator fixes, OS noise
        and a crashed phase's new files resume."""
        reports: dict[str, str] = {"goal": goal}
        for idx, phase in enumerate(phases):
            name = phase["name"]
            prior = self.state.completed.get(f"phase:{name}")
            if not isinstance(prior, dict) or prior.get("status") != "passed":
                continue
            recorded = prior.get("binding")
            if (not isinstance(recorded, dict)
                    or recorded.get("version") != RESUME_BINDING_VERSION):
                return self._refuse_resume(name, "unbound_legacy")
            current = self._phase_binding(phases, idx, goal, reports)
            for field_name, reason in RESUME_DRIFT_FIELDS:
                if recorded.get(field_name) != current[field_name]:
                    return self._refuse_resume(name, reason)
            outputs = prior.get("outputs")
            if not isinstance(outputs, dict):
                return self._refuse_resume(name, "outputs_unrecorded")
            reports[name] = prior.get("report", "")
        workspace = self.root / "workspace"
        for rel, (_idx, name, entry) in sorted(
                self._expected_outputs(phases).items(),
                key=lambda item: (item[1][0], item[0])):
            if path_entry(workspace, rel) != entry:
                return self._refuse_resume(name, "reused_output_changed",
                                           path=rel)
        return None

    def _expected_outputs(self, phases: list[dict]
                          ) -> dict[str, tuple[int, str, str]]:
        """Path -> (phase index, phase, entry) every reused path must hold.

        The expected entry for a path is the one recorded by the LAST
        journaled phase record that touched it, in journal order, whether
        that record passed or halted and even when a later record of the
        same phase superseded it: a halted phase's edits stay in the
        workspace after the phase later passes without touching them again.
        The path is released (not bound) only when that last toucher is a
        phase rerunning now, i.e. one whose latest record is not a pass;
        the rerun may legitimately change what it wrote. Everything else,
        including a path a superseded halted record left, is bound to that
        record's post-state entry, so it cannot be swapped before resume.
        A record without a known outputs map (snapshot failed, crash)
        touches nothing, so an earlier toucher's entry still applies and
        any change refuses: fail closed."""
        index = {phase["name"]: idx for idx, phase in enumerate(phases)}
        rerunning = set()
        for name in index:
            latest = self.state.completed.get(f"phase:{name}")
            if not isinstance(latest, dict) or latest.get("status") != "passed":
                rerunning.add(name)
        last: dict[str, tuple[str, str]] = {}
        for step_key, record in self.state.history:
            name = step_key[len("phase:"):]
            if (not step_key.startswith("phase:") or name not in index
                    or not isinstance(record, dict)):
                continue
            outputs = record.get("outputs")
            for rel, entry in (outputs if isinstance(outputs, dict)
                               else {}).items():
                last[rel] = (name, entry)
        return {rel: (index[name], name, entry)
                for rel, (name, entry) in last.items()
                if name not in rerunning}

    def _refuse_resume(self, phase: str, reason: str,
                       path: str | None = None) -> PhaseOutcome:
        detail = {"path": path} if path is not None else {}
        self.events.emit("resume_refused", run_id=self.run_id, phase=phase,
                         reason=reason, remedy="new_run", **detail)
        changed = f" changed {path!r}" if path is not None else ""
        return PhaseOutcome(
            phase, "needs_human",
            f"resume refused at phase {phase!r} ({reason}){changed}: a "
            "recorded acceptance is reused only under the exact goal, "
            "workflow, phase contract and inputs it was verified against, "
            "and only while the files it produced are unchanged; it is never "
            "silently re-executed. Start a new run with this workflow and "
            f"goal instead of resuming run {self.run_id}.")

    def _configure_maiden_voyages(self, workflow: dict) -> None:
        self._maiden_fingerprints: dict[str, str] = {}
        self._approved_maiden = approved_fingerprints(self.root)
        for phase in workflow.get("phases", []):
            if "phase_type" not in phase:
                continue
            name = str(phase.get("name", "(unnamed)"))
            if phase.get("parallel"):
                raise MaidenConfigError(
                    f"phase {name!r}: phase_type is not supported in a "
                    "parallel group; stage that workflow sequentially first")
            if phase.get("mode") == "adversarial":
                raise MaidenConfigError(
                    f"phase {name!r}: adversarial phases are read-only "
                    "decision protocols and cannot declare phase_type")
            if phase.get("allow_network"):
                raise MaidenConfigError(
                    f"phase {name!r}: a maiden phase cannot allow network "
                    "because remote side effects cannot be staged or undone")
            agent_name = phase.get("agent", "orchestrator")
            if self.roles.get(agent_name).kind != "worker":
                raise MaidenConfigError(
                    f"phase {name!r}: phase_type is supported only on worker "
                    "phases with workspace artifacts")
            _phase_type, fingerprint = phase_fingerprint(phase)
            self._maiden_fingerprints[name] = fingerprint

    def _run_maiden_phase(
        self,
        phase: dict,
        task: str,
        workspace: Path,
        fingerprint: str,
    ) -> PhaseOutcome:
        name = phase["name"]
        phase_type = str(phase["phase_type"])
        _proposal_dir, staged_workspace, _proposal_path = proposal_paths(
            self.root, self.run_dir, fingerprint)
        baseline_sha = workspace_sha256(workspace)
        clone_workspace(workspace, staged_workspace)

        proposal_ledger = OwnershipLedger(
            path=staged_workspace.parent / "OWNERSHIP.yaml",
            schema_version=self.ledger.schema_version,
            agent_lanes={
                agent: list(globs)
                for agent, globs in self.ledger.agent_lanes.items()
            },
            collaborative=list(self.ledger.collaborative),
            operator=list(self.ledger.operator),
            files=dict(self.ledger.files),
            claim_event="ownership_proposed",
        )
        proposal_ledger.save()
        registry = ToolRegistry()
        blast_radius = self._phase_blast_radius(phase, staged_workspace)
        register_builtin(
            registry,
            workspace=staged_workspace,
            ledger=proposal_ledger,
            events=self.events,
            memory=None,
            provenance=f"run {self.run_id}, maiden phase {name}",
            blast_radius=blast_radius,
            unreadable_paths=self._unreadable_paths,
        )
        register_plugins(registry, self.plugins)
        staged_phase = dict(phase)
        staged_phase["deny_tools"] = sorted(
            set(phase.get("deny_tools", []))
            | {"save_fact", "expire_fact", "request_change"})
        outcome = self._execute_standard_phase(
            staged_phase,
            task,
            workspace=staged_workspace,
            registry=registry,
            blast_radius=blast_radius,
        )
        if outcome.status != "passed":
            self.events.emit(
                "maiden_failed",
                phase=name,
                phase_type=phase_type,
                fingerprint=fingerprint,
                status=outcome.status,
            )
            return outcome

        staged_sha = workspace_sha256(staged_workspace)
        ownership_sha = (
            sha256_file(self.ledger.path)
            if self.ledger.path.is_file() else "")
        proposed_ownership_sha = sha256_file(proposal_ledger.path)
        proposal_path = write_proposal(
            self.root,
            self.run_dir,
            phase,
            fingerprint,
            baseline_sha,
            staged_sha,
            outcome.report,
            self._workflow_ref,
            self._workflow_sha256,
            ownership_sha,
            proposed_ownership_sha,
        )
        self.events.emit(
            "maiden_proposed",
            phase=name,
            phase_type=phase_type,
            fingerprint=fingerprint,
            proposal=str(proposal_path.relative_to(self.root)),
            staged_workspace=str(staged_workspace.relative_to(self.root)),
            baseline_sha256=baseline_sha,
            staged_sha256=staged_sha,
            workflow_sha256=self._workflow_sha256,
            ownership_sha256=ownership_sha,
            proposed_ownership_sha256=proposed_ownership_sha,
            report_sha256=text_sha256(outcome.report),
        )
        return PhaseOutcome(
            name,
            "needs_approval",
            f"maiden output staged at "
            f"{staged_workspace.parent.relative_to(self.root)}; inspect it, then "
            f"run: harnessie approve-maiden {self.run_id} {name}",
        )

    def _check_inward_manifest(self) -> PhaseOutcome | None:
        manifest_path = self.root / "INWARD_MANIFEST.yaml"
        if not manifest_path.exists():
            return None
        result = verify_inward_manifest(self.root, manifest_path)
        event_data = {
            "manifest": "INWARD_MANIFEST.yaml",
            "manifest_sha256": result.manifest_sha256,
            "files": len(result.files),
        }
        if result.ok:
            self.events.emit("inward_manifest_verified", **event_data)
            return None
        problems = result.problems[:20]
        if result.policy == "record":
            self.events.emit(
                "inward_manifest_divergence",
                **event_data,
                policy="record",
                problems=problems,
            )
            return None
        self.events.emit(
            "inward_manifest_refused",
            **event_data,
            policy="refuse",
            problems=problems,
        )
        return PhaseOutcome(
            "(integrity)", "needs_human",
            "inward manifest divergence; run refused before model dispatch: "
            + "; ".join(problems[:5]))

    def _event_history(self) -> list[dict]:
        path = self.run_dir / "events.jsonl"
        if not path.exists():
            return []
        history = []
        for line in journal_lines(path.read_text(encoding="utf-8")):
            if not line.strip():
                continue
            try:
                history.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return history

    def _configure_blast_radius(self, workflow: dict) -> None:
        self._blast_history = self._event_history()
        self._blast_run_limits = parse_limits(
            workflow.get("blast_radius"), "workflow")
        self._blast_phase_limits = {}
        for phase in workflow.get("phases", []):
            name = str(phase.get("name", "(unnamed)"))
            self._blast_phase_limits[name] = parse_limits(
                phase.get("blast_radius"), f"phase {name!r}")
        self._run_blast_radius = RunBlastRadius.from_events(
            self._blast_run_limits, self._blast_history)

    def _phase_blast_radius(
        self, phase: dict, workspace: Path,
    ) -> PhaseBlastRadius | None:
        limits: BlastRadiusLimits = self._blast_phase_limits[phase["name"]]
        if not limits.active and not self._blast_run_limits.active:
            return None
        workspace_root = self.root / "workspace"
        try:
            relative = workspace.resolve().relative_to(workspace_root.resolve())
            namespace = ("workspace" if relative == Path(".")
                         else relative.as_posix())
        except ValueError:
            namespace = workspace.resolve().as_posix()
        return PhaseBlastRadius.from_events(
            phase["name"], namespace, workspace, limits, self._run_blast_radius,
            self.events, self._blast_history)

    def _persist_strip_map(self) -> None:
        """Save the run's strip map to its operator-boundary home if the
        boundary is on and the map is intact. A corrupt map is never
        overwritten (it refuses in save()); its degradation is surfaced as an
        event so the operator sees rehydration is disabled."""
        if self.strip_map is None:
            return
        notice = self.strip_map.degradation_notice()
        if notice:
            self.events.emit("boundary_degraded", run_id=self.run_id,
                             detail=notice)
            return
        self.strip_map.save()

    def _run_parallel_group(
        self,
        phases: list[dict],
        reports: dict[str, str],
    ) -> list[PhaseOutcome]:
        try:
            conflicts = parallel_write_conflicts(phases)
        except WriteDeclarationError as exc:
            detail = str(exc)
            self.events.emit(
                "parallel_write_declaration_invalid",
                group=phases[0].get("parallel"),
                phases=[phase["name"] for phase in phases],
                detail=detail,
            )
            report = (
                "invalid parallel write declaration: " + detail + "; "
                "declare a writes list for every phase using exact files or "
                "directory roots ending in '/'"
            )
            return [PhaseOutcome(phase["name"], "needs_human", report)
                    for phase in phases]
        if conflicts:
            first = conflicts[0]
            involved = sorted({conflict.left_phase for conflict in conflicts} |
                              {conflict.right_phase for conflict in conflicts})
            paths = sorted({conflict.left.raw for conflict in conflicts} |
                           {conflict.right.raw for conflict in conflicts})
            self.events.emit(
                "parallel_write_conflict",
                group=phases[0].get("parallel"),
                phases=involved,
                paths=paths,
                conflicts=[{
                    "left_phase": conflict.left_phase,
                    "left": conflict.left.raw,
                    "right_phase": conflict.right_phase,
                    "right": conflict.right.raw,
                } for conflict in conflicts],
            )
            report = (
                "declared write-path conflict: "
                f"phases {first.left_phase!r} ({first.left.raw!r}) and "
                f"{first.right_phase!r} ({first.right.raw!r}) overlap; "
                "make every parallel phase's writes declaration disjoint and resume"
            )
            return [PhaseOutcome(phase["name"], "needs_human", report)
                    for phase in phases]
        snapshot = dict(reports)
        self.events.emit("parallel_group_start",
                         group=phases[0].get("parallel"),
                         phases=[p["name"] for p in phases])
        with ThreadPoolExecutor(max_workers=len(phases)) as pool:
            futures = [
                pool.submit(self._run_parallel_phase, phase, snapshot)
                for phase in phases
            ]
            outcomes = [future.result() for future in futures]
        self.events.emit("parallel_group_done",
                         group=phases[0].get("parallel"),
                         statuses={o.phase: o.status for o in outcomes})
        return outcomes

    def _run_parallel_phase(
        self,
        phase: dict,
        reports: dict[str, str],
    ) -> PhaseOutcome:
        name = phase["name"]
        if phase.get("mode") == "adversarial":
            return PhaseOutcome(
                name, "needs_human",
                "adversarial phases cannot run inside a parallel worker group")
        if self.state.has(f"phase:{name}"):
            prior = self.state.result(f"phase:{name}")
            if prior.get("status") == "passed":
                return PhaseOutcome(name, "skipped_resume",
                                    prior.get("report", ""))
        phase_budget = self.budget.child()
        if phase_budget.exhausted:
            return PhaseOutcome(
                name, "needs_human",
                "run budget exhausted before this parallel phase started; "
                "raise the ceiling in config/models.yaml (budget:) and resume "
                "the run")
        workspace = self.root / "workspace" / ".phases" / name
        workspace.mkdir(parents=True, exist_ok=True)
        blast_radius = self._phase_blast_radius(phase, workspace)
        registry = ToolRegistry()
        register_builtin(registry, workspace=workspace,
                         ledger=self.ledger.isolated_view(), events=self.events,
                         memory=self.memory,
                         provenance=f"run {self.run_id}, phase {name}",
                         blast_radius=blast_radius,
                         unreadable_paths=self._unreadable_paths)
        register_plugins(registry, self.plugins)
        task = self._render_task(phase, reports)
        outcome = self._execute_standard_phase(
            phase, task, workspace=workspace, registry=registry,
            budget=phase_budget, blast_radius=blast_radius)
        outcome.spent_usd = round(phase_budget.spent_usd, 6)
        outcome.spent_tokens = phase_budget.spent_tokens
        # charges flowed to self.budget live via the child budget; no merge here
        self.events.emit("phase_done", phase=name, status=outcome.status,
                         parallel=phase.get("parallel"),
                         workspace=str(workspace),
                         spent_usd=round(self.budget.spent_usd, 4),
                         spent_tokens=self.budget.spent_tokens,
                         phase_spent_usd=outcome.spent_usd,
                         phase_spent_tokens=outcome.spent_tokens,
                         **({"halt_reason": outcome.halt_reason} if outcome.halt_reason else {}))
        return outcome

    def _render_task(self, phase: dict, reports: dict[str, str]) -> str:
        name = phase["name"]
        task = phase["task"]
        for key, value in reports.items():
            text = str(value)
            if key != "goal":
                text, flags = guard_result(text, source=f"phase:{key}")
                if flags:
                    self.events.emit("injection_flag", phase=name,
                                     source=f"phase:{key}", flags=flags)
            task = task.replace("{" + key + "}", text)
        if phase.get("inject_memory_status"):
            task = task.rstrip() + "\n\n" + self._memory_status_block()
        return task

    def _execute_standard_phase(
        self,
        phase: dict,
        task: str,
        workspace: Path,
        registry: ToolRegistry,
        budget: Budget | None = None,
        blast_radius: PhaseBlastRadius | None = None,
    ) -> PhaseOutcome:
        previous = registry.blast_radius
        registry.blast_radius = blast_radius
        try:
            return self._execute_standard_phase_inner(
                phase, task, workspace, registry, budget)
        finally:
            registry.blast_radius = previous

    def _execute_standard_phase_inner(
        self,
        phase: dict,
        task: str,
        workspace: Path,
        registry: ToolRegistry,
        budget: Budget | None = None,
    ) -> PhaseOutcome:
        name = phase["name"]
        task_class = phase.get("task_class", "default")
        refusal = self._reserved_refusal(task_class)
        if refusal:
            return PhaseOutcome(name, "needs_human", refusal)
        route, escalate_fn, refusal = self._resolve_cascade(
            phase, self.router.route(task_class), budget)
        if refusal:
            return PhaseOutcome(name, "needs_human", refusal)
        checks = [Check(**c) for c in phase.get("verify", {}).get("checks", [])]
        verifier_name = phase.get("verify", {}).get("verifier")
        agent_name = phase.get("agent", "orchestrator")
        max_steps = int(phase.get("max_steps", 40))
        deny_tools = frozenset(phase.get("deny_tools", []))
        allow_network = bool(phase.get("allow_network", False))
        try:
            readonly_paths = registry.readonly_paths_for(agent_name)
        except ValueError as exc:
            self.events.emit("lane_confinement_refused", phase=name,
                             agent=agent_name, detail=str(exc))
            return PhaseOutcome(
                name, "needs_human",
                f"invalid ownership lane confinement: {exc}")

        if self.roles.get(agent_name).kind == "orchestrator":
            result = self._run_role(agent_name, task, route, max_steps=max_steps,
                                    deny_tools=deny_tools,
                                    allow_network=allow_network,
                                    registry=registry,
                                    budget=budget)
            return PhaseOutcome(
                name, "passed" if result.ok else "needs_human", result.report,
                halt_reason="mock_no_action" if (
                    result.stop == "no_action" and self.router.spec_for(route).provider == "mock"
                ) else None)

        consent_required = bool(phase.get("consent", True))
        gate = VerificationGate(
            workspace=workspace, proofs=self.proofs,
            events=self.events,
            max_attempts=int(phase.get("verify", {}).get("max_attempts", 3)))
        prev_handler = registry.approval_handler
        registry.approval_handler = self._approval_handler_for(
            name, frozenset(phase.get("approve_tools", [])))
        try:
            gres: GateResult = gate.run(
                task=task,
                attempt_fn=lambda t, r: self._run_role(
                    agent_name, t, r, max_steps=max_steps,
                    deny_tools=deny_tools, allow_network=allow_network,
                    consent_required=consent_required, registry=registry,
                    budget=budget),
                verify_fn=(
                    (lambda worker_report: self._run_role(
                        verifier_name,
                        self._verifier_task(task, phase, worker_report),
                        self.router.route(
                            phase.get("verify", {}).get("task_class", "verify")),
                        max_steps=20,
                        registry=registry,
                        budget=budget))
                    if verifier_name else None),
                checks=checks,
                route=route,
                allow_network=allow_network,
                harness_checks=self._harness_checks(phase),
                escalate_fn=escalate_fn,
                blast_radius=registry.blast_radius,
                readonly_paths=readonly_paths,
                unreadable_paths=registry.unreadable_paths)
        finally:
            registry.approval_handler = prev_handler
        return PhaseOutcome(name, gres.status, gres.final_report)

    def _load_boundary(self):
        """Boundary opt-in from config/boundary.yaml. Absent file or
        `enabled: false` -> boundary off (None), and the run behaves exactly
        as 0.6. When on, the strip map lives in the run dir's sibling
        `.boundary/` (outside every run artifact) and rehydration grants load
        from the named policy (deny-all if unnamed)."""
        path = self.root / "config" / "boundary.yaml"
        if not path.exists():
            return None, None, None
        cfg = read_document(path, "boundary")
        if not cfg.get("enabled"):
            return None, None, None
        boundary = Boundary(include_contextual=bool(cfg.get("include_contextual")))
        # A run with journaled steps is a resume: the strip map must already
        # exist, so its absence fails closed rather than starting fresh.
        resumed = bool(self.state.completed)
        strip_map = StripMap.open(self.root, self.run_id, expect_existing=resumed)
        grants_path = self.root / str(cfg.get("rehydration_grants",
                                              "config/rehydration-grants.yaml"))
        grants = RehydrationGrants.load(grants_path)
        return boundary, strip_map, grants

    def _reserved_refusal(self, task_class: str) -> str | None:
        """The reserved pre-gate (0.7, adopted via decisions/AIDR-0004): a
        work class named under reserved: in config/cascade.yaml never reaches
        any model at any tier. The human-only Arbitration rule, generalized
        and enforced as config rather than convention."""
        if self.cascade.is_reserved(task_class):
            return (f"work class {task_class!r} is reserved: it never reaches "
                    "any model at any tier (config/cascade.yaml, reserved:). "
                    "This work belongs to the operator — do it directly, or "
                    "remove the class from reserved: if that is wrong, then "
                    "resume the run")
        return None

    def _resolve_cascade(self, phase: dict, route: Route,
                         budget: Budget | None = None):
        """Cascade opt-in resolution shared by the sequential and parallel
        dispatch sites. Returns (route, escalate_fn, refusal). refusal is
        None when resolved; otherwise the fail-closed message for a cascade
        reference the config does not know (no model is ever dispatched)."""
        cascade_name = phase.get("cascade")
        if not cascade_name:
            return route, None, None
        try:
            policy = self.cascade.policy(str(cascade_name))
        except ValueError as exc:
            return route, None, (
                f"{exc}; fix the phase's cascade reference in the workflow "
                "or add the policy to config/cascade.yaml, then resume the run")
        return (Route(policy.ladder[0], route.effort),
                self._cascade_escalator(policy, phase["name"],
                                        budget or self.budget), None)

    def _cascade_escalator(self, policy: CascadePolicy, phase_name: str,
                           budget: Budget):
        """Policy-driven gate escalation for a cascade-opted phase.

        Motion order per failing attempt: sideways first (refusal and
        availability move to the tier's next configured fallback, same tier,
        never up), then effort within the tier (the 0.6 motion), then a tier
        climb as the policy's decision — and an approved climb is still
        refused when the remaining run budget cannot cover its worst-case
        first turn. Every tier decision is an event so routing drift stays
        visible."""
        climbs = {"used": 0}

        def escalate(route: Route, verdict) -> Route | None:
            reason = _escalation_reason(verdict)
            if reason in SIDEWAYS_REASONS:
                alts = self.router.fallbacks.get(route.tier, [])
                if route.alt < len(alts):
                    self.events.emit(
                        "cascade_decision", phase=phase_name,
                        policy=policy.name, action="sideways",
                        tier=route.tier,
                        reason=f"{reason} moves sideways to "
                               f"{alts[route.alt].model_id} (fallback "
                               f"{route.alt + 1} of {len(alts)})")
                    return Route(route.tier, route.effort, route.alt + 1)
                if reason == "availability":
                    self.events.emit(
                        "cascade_decision", phase=phase_name,
                        policy=policy.name, action="hold", tier=route.tier,
                        reason="availability failure with no fallback left; "
                               "holding (availability never climbs)")
                    return route
                # refusal with every fallback spent falls through: the policy
                # decides (a contained policy can never name refusal)
            e_idx = EFFORT_LEVELS.index(route.effort)
            if e_idx < len(EFFORT_LEVELS) - 1:
                return Route(route.tier, EFFORT_LEVELS[e_idx + 1], route.alt)
            decision = policy.next_tier(route.tier, climbs["used"], reason)
            if decision.action == "climb":
                target = self.router.spec_for(Route(decision.tier, "medium"))
                estimate = _climb_cost_estimate(target)
                remaining = budget.max_usd - budget.spent_usd
                if estimate > remaining:
                    self.events.emit(
                        "cascade_decision", phase=phase_name,
                        policy=policy.name, action="refused_headroom",
                        tier=decision.tier,
                        reason=f"climb to {decision.tier} needs "
                               f"~${estimate:.4f} and ${remaining:.4f} of "
                               "the run budget remains; refused before "
                               "dispatch")
                    return None         # an escalation never busts the ceiling
                self.events.emit("cascade_decision", phase=phase_name,
                                 policy=policy.name, action="climb",
                                 tier=decision.tier, reason=decision.reason)
                climbs["used"] += 1
                return Route(decision.tier, "medium")
            self.events.emit("cascade_decision", phase=phase_name,
                             policy=policy.name, action=decision.action,
                             tier=decision.tier, reason=decision.reason)
            if decision.action == "hold":
                return route            # retry reformulated on the same rung
            return None                 # exhausted: gate hands to the operator

        return escalate

    def _stamp_phase_cost(
        self,
        outcome: PhaseOutcome,
        start_usd: float,
        start_tokens: int,
    ) -> None:
        outcome.spent_usd = round(self.budget.spent_usd - start_usd, 6)
        outcome.spent_tokens = self.budget.spent_tokens - start_tokens

    # -- governance helpers ----------------------------------------------------

    def _approval_handler_for(self, phase_name: str,
                              approve_tools: frozenset[str]):
        """Per-phase approval handler. Operator actions enter the SAME audit
        stream as agent actions: every grant and every denial is an event.
        Precedence: an invalid policy or explicit policy deny is decided
        first; only then a workflow preapproval, a policy allow, the TTY."""
        def handler(tool: str, args: dict) -> bool:
            policy = self.approval_policy
            if policy is not None and policy.mandatory_denial(phase_name, tool):
                self.events.emit("approval_denied", tool=tool, phase=phase_name,
                                 source="policy-file")
                if policy.problems:
                    self.events.emit("approval_policy_invalid",
                                     phase=phase_name,
                                     problems=policy.problems)
                return False
            if tool in approve_tools:
                self.events.emit("approval_granted", tool=tool,
                                 phase=phase_name, source="workflow-config")
                return True
            if policy is not None:
                decision = policy.decide(phase_name, tool, args)
                if decision is not None:
                    kind = "approval_granted" if decision else "approval_denied"
                    self.events.emit(kind, tool=tool, phase=phase_name,
                                     source="policy-file")
                    return decision
            if self.interactive_approvals:
                decision = tty_approval(phase_name, tool, args)
                if decision is not None:
                    kind = "approval_granted" if decision else "approval_denied"
                    self.events.emit(kind, tool=tool, phase=phase_name,
                                     source="tty")
                    return decision
            self.events.emit("approval_denied", tool=tool,
                             phase=phase_name, source="default-deny")
            return False
        return handler

    def _harness_checks(self, phase: dict) -> list:
        """Deterministic checks the harness runs itself (no shell, no sandbox
        needed) — currently memory_lint: index/provenance consistency."""
        from .verify import CheckResult
        checks = []
        if phase.get("verify", {}).get("memory_lint"):
            def memory_lint(attempt: int) -> CheckResult:
                problems = self.memory.lint()
                return CheckResult(
                    "memory-lint", not problems,
                    "\n".join(problems) if problems
                    else "memory index and provenance consistent")
            checks.append(memory_lint)
        return checks

    def _memory_status_block(self) -> str:
        """Deterministic memory digest injected into triage-style phases."""
        lines = ["## Memory status (harness-injected)", "", "### Index",
                 self.memory.context_block(), "",
                 "### Stale facts (past verify_by)"]
        stale = self.memory.stale_facts()
        if stale:
            lines += [f"- {f['slug']} (verify_by {f['verify_by']}): {f['title']}"
                      for f in stale]
        else:
            lines.append("(none)")
        lines += ["", "### Recent run outcomes"]
        runs_dir = self.root / "runs"
        listed = 0
        if runs_dir.exists():
            for run_dir in sorted(runs_dir.iterdir(), reverse=True):
                if run_dir.name == self.run_id or listed >= 5:
                    continue
                journal = run_dir / "journal.jsonl"
                if not journal.exists():
                    continue
                phases = []
                for line in journal_lines(journal.read_text(encoding="utf-8")):
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if rec.get("kind") == "step_done":
                        key = rec.get("step_key", "")
                        status = (rec.get("result") or {}).get("status", "?")
                        phases.append(f"{key.removeprefix('phase:')}={status}")
                lines.append(f"- run {run_dir.name}: "
                             + (", ".join(phases) or "(no phases journaled)"))
                listed += 1
        if listed == 0:
            lines.append("(no prior runs)")
        return "\n".join(lines)

    # -- adversarial contested phases -----------------------------------------

    def _run_adversarial_phase(self, name: str, phase: dict,
                               task: str) -> PhaseOutcome:
        """Positions -> objections -> record -> convergence or human.

        The record lives under runs/<id>/decisions/ — outside the workspace
        jail, unreachable by agents. Arbitration is human-only: on resume this
        method re-lints the record instead of re-running positions (re-running
        would overwrite recorded dissent, which is never done)."""
        decisions_dir = self.run_dir / "decisions"
        record_path = decisions_dir / f"DR-{name}.md"

        if record_path.exists():
            lint = lint_record_file(record_path)
            if "human-arbitrated" in lint["claims"]:
                # The operator's arbitration is itself an audited action in
                # the composite timeline, same stream as agent actions.
                self.events.emit("operator_action", action="arbitration",
                                 phase=name, record=str(record_path))
                self.events.emit("decision_arbitrated", phase=name,
                                 record=str(record_path),
                                 decision=lint["decision"][:300])
                return PhaseOutcome(
                    name, "passed",
                    f"Arbitrated decision: {lint['decision']}\n"
                    f"(record: {record_path}, claims: {lint['claims']})")
            self.events.emit("needs_arbitration", phase=name,
                             record=str(record_path), errors=lint["errors"])
            return PhaseOutcome(
                name, "needs_arbitration",
                f"decision record awaits human arbitration: {record_path}\n"
                "Edit the Arbitration section in your own words, set "
                "status: arbitrated and a decided: date, then resume the run."
                + (f"\nlint errors to fix: {lint['errors']}" if lint["errors"] else ""))

        # Position round: identical brief, isolated contexts, read-only grants.
        deny = self.registry.side_effect_tools()
        specs = phase.get("positions", []) or []
        positions: list[PositionRecord] = []
        routes: list[Route] = []
        seen_labels: dict[str, int] = {}
        for pos_spec in specs:
            agent = pos_spec.get("agent", "implementer")
            n = seen_labels.get(agent, 0) + 1
            seen_labels[agent] = n
            label = agent if n == 1 else f"{agent}-{n}"
            pos_class = pos_spec.get("task_class",
                                     phase.get("task_class", "default"))
            refusal = self._reserved_refusal(pos_class)
            if refusal:
                return PhaseOutcome(name, "needs_human", refusal)
            route = self.router.route(pos_class)
            spec = self.router.spec_for(route)
            pos_task = (
                f"{task}\n\n## Position protocol\n"
                "You are one of several agents forming INDEPENDENT positions on "
                "this question. You have read-only access: inspect, do not build. "
                "You have not been shown the other positions; do not speculate "
                "about them. End your task_complete report with exactly one JSON "
                'object: {"stance": "recommend|oppose|alternative|abstain", '
                '"summary": "<one sentence>"} — your prose argument goes before it.')
            result = self._run_role(agent, pos_task, route,
                                    max_steps=int(phase.get("max_steps", 20)),
                                    deny_tools=deny)
            parsed = parse_stance(result.report) if result.ok else None
            if parsed is None:
                # fail closed: an unparseable stance is dissent, not silence
                stance, summary = "abstain", (
                    f"(stance unparseable; loop stop: {result.stop} — treated "
                    "as dissent, forcing arbitration)")
            else:
                stance, summary = parsed["stance"], parsed["summary"]
            positions.append(PositionRecord(
                label=label, agent=agent, model_id=spec.model_id,
                provider=spec.provider, stance=stance, summary=summary,
                prose=result.report))
            routes.append(route)
            self.events.emit("position_recorded", phase=name, label=label,
                             model=spec.model_id, stance=stance)

        # Objection rounds (bounded): every agent sees the other positions and
        # returns objections or an explicit no-new-objection marker.
        objections: list[dict[str, str]] = []
        forced_dissent = any(p.summary.startswith("(stance unparseable") for p in positions)
        for _ in range(max(1, int(phase.get("rebuttal_rounds", 1)))):
            new_in_round: list[dict[str, str]] = []
            for pos, route in zip(positions, routes):
                others = "\n\n".join(
                    f"### {p.label} — stance: {p.stance}\nsummary: {p.summary}\n"
                    f"{p.prose}"
                    for p in positions if p.label != pos.label)
                standing = "\n".join(f"- {o['by']}: {o['text']}" for o in objections)
                obj_task = (
                    f"{task}\n\n## Objection round\n"
                    f"Your recorded position ({pos.label}): stance {pos.stance} — "
                    f"{pos.summary}\n\n## Other positions\n{others}\n\n"
                    + (f"## Standing objections\n{standing}\n\n" if standing else "")
                    + "Review the other positions for concrete failure modes, "
                    "contradictions, or risks. End your task_complete report with "
                    'exactly one JSON object: {"objections": ["<concrete objection>", '
                    '...], "no_new_objection": true|false}. An empty list with '
                    "no_new_objection true means you stand down.")
                result = self._run_role(pos.agent, obj_task, route,
                                        max_steps=int(phase.get("max_steps", 20)),
                                        deny_tools=deny)
                parsed = parse_objection_response(result.report) if result.ok else None
                if parsed is None:
                    new_in_round.append({
                        "by": pos.label, "to": "the record",
                        "text": f"(unparseable objection response; loop stop: "
                                f"{result.stop} — treated as dissent, fail closed)"})
                else:
                    for objection in parsed["objections"]:
                        new_in_round.append({"by": pos.label, "to": "the record",
                                             "text": objection})
                    if not parsed["objections"] and not stood_down(parsed):
                        new_in_round.append({
                            "by": pos.label, "to": "the record",
                            "text": "(no explicit stand-down: empty objection "
                                    "list without literal no_new_objection "
                                    "true; treated as dissent, fail closed)"})
            for o in new_in_round:
                self.events.emit("objection_recorded", phase=name, by=o["by"],
                                 text=o["text"][:200])
            objections.extend(new_in_round)
            if not new_in_round:
                break   # Turnfile convergence: a full quiet round ends the loop

        # Assembly — by the harness, never an agent. Dissent is never deleted.
        record_text = assemble_record(
            record_id=f"DR-{name}", title=f"Contested phase: {name}",
            question=task, context=(
                f"Contested decision raised by workflow phase {name!r} in run "
                f"{self.run_id}. Assembled by the harness from "
                f"{len(positions)} independent position(s)."),
            arbiter=str(phase.get("arbiter", "operator")),
            positions=positions, objections=objections,
            evidence=[f"runs/{self.run_id}/events.jsonl — hash-chained event "
                      "log evidencing isolated position generation"])
        decisions_dir.mkdir(parents=True, exist_ok=True)
        record_path.write_text(record_text, encoding="utf-8")
        write_position_sidecar(record_path, positions)
        lint = lint_record(record_text, positions=positions)
        self.events.emit("decision_assembled", phase=name,
                         record=str(record_path), claims=lint["claims"],
                         errors=lint["errors"])

        mode = phase.get("arbitration", "convergence")
        if (mode == "convergence" and not forced_dissent
                and converged(positions, objections) and not lint["errors"]):
            self.events.emit("decision_converged", phase=name,
                             record=str(record_path))
            summary = "; ".join(f"{p.label}: {p.summary}" for p in positions)
            return PhaseOutcome(
                name, "passed",
                f"Converged without arbitration — all positions recommend. "
                f"{summary}\n(record: {record_path}, claims: {lint['claims']})")

        self.events.emit("needs_arbitration", phase=name,
                         record=str(record_path))
        return PhaseOutcome(
            name, "needs_arbitration",
            f"contested decision awaits human arbitration: {record_path}\n"
            "Edit the Arbitration section in your own words (address every "
            "objection), set status: arbitrated and a decided: date, then "
            "resume the run.")

    @staticmethod
    def _verifier_task(task: str, phase: dict, worker_report: str) -> str:
        criteria = phase.get("verify", {}).get("criteria", "")
        return (
            "Verify completed work against its acceptance criteria.\n\n"
            f"## Original task\n{task}\n\n"
            f"## Acceptance criteria\n{criteria or '(derive from the task)'}\n\n"
            f"## Worker's final report (claims, unverified)\n{worker_report}\n\n"
            "Inspect the actual artifacts in the workspace with your tools. "
            "Treat the report as claims to test, not facts. Then call "
            "task_complete with your JSON verdict.")
