# Harnessie

[![Project Status: Active – The project has reached a stable, usable state and is being actively developed.](https://www.repostatus.org/badges/latest/active.svg)](https://www.repostatus.org/#active)

An AI agent says a change is ready. Harnessie checks what can be reproduced before we accept it.

Run our own checks against the finished workspace and keep the report. Add a separate verifier model when the remaining claims need artifact inspection. The result tells us whether to proceed, fix a failed check, or obtain evidence the verifier couldn't establish.

Start with a change we already have. Keep the coding tool and workflow we already use.

[Try the interactive Café example](docs/try.html) to see which test caught the bug and which guarded existing behavior. The 1.6 experiment replays [recorded outcomes](examples/compare-pytest/receipt.md) without a model or installation.

## Did the fix change the result?

[Harnessie 1.6.0](audits/release-1.6.0.md) ships two experimental comparison modes on GitHub and PyPI.

For a local Python change, try the [experimental named pytest comparison](examples/compare-pytest/README.md). It compares the working files against a Git baseline and checks what code the selected example actually imported. The separate command comparison below reports command outcomes only.

With Harnessie 1.6.0 installed, run the same reviewed commands against two separate prepared directories. Use disposable copies with matching tests and dependencies. Each command runs inside its workspace and can change files there. The sandbox denies network access. No model runs.

Replace: BEFORE_PATH -> path to the original workspace.
Replace: AFTER_PATH -> path to the proposed workspace.
Replace: TEST_COMMAND -> the same reviewed regression test command for both workspaces.
Replace: RECEIPT_PATH -> a new report directory outside both workspaces.
Customize
```bash
harnessie compare --before "BEFORE_PATH" --after "AFTER_PATH" --check "TEST_COMMAND" --report-dir "RECEIPT_PATH"
```
Repeat `--check` for independent checks. Optionally supply one public `--label` per command in order. Inspect the original failure, test contents and environment before concluding the fix worked. A missing dependency can also produce a failing command.

| Exit | Comparison outcome |
|---|---|
| 0 | At least one command failed before and all passed after, with complete results |
| 1 | A command failed after the change, including timeouts and resource failures |
| 2 | No demonstrated transition, incomplete comparison or invalid inputs |

Share only reviewed `receipt.md` or `receipt.json`. They include labels and outcomes. Keep the before and after folders private because they contain commands and output. The receipt is an unsigned summary. Its digest lets a reader compare the JSON with the Markdown. It does not establish authorship or approve a change.

## A recorded result

From the [first-trial example](examples/verify-first-trial/README.md), recorded on 2026-11-25 with Harnessie 1.5.1 installed from PyPI (an excerpt of the report). A `slugify` function was meant to lowercase titles and remove punctuation; the check exercises both claims:

```
# Verification report: FAILED
- verifier model: (none — deterministic checks only)
- harness: harnessie 1.5.1
- checks network: denied
- exit code: 1 (0 verified / 1 failed / 2 cannot verify, fail closed)

### [FAIL] check-1
AssertionError: 'ready,-set:-go!' != 'ready-set-go'
```

In the recorded release, after the fix, the same criteria and the same check return `VERIFIED` with exit 0. With no check supplied, checks-only mode returns `CANNOT VERIFY` with exit 2. The example holds the files, the exact commands and the recorded report excerpts. It is a reproducible example, not an external adoption receipt or a model review.

<a id="quick-start"></a>

## Learning path

1. Follow the [tutorial](docs/tutorial.md). Ten steps, from install to reading a verdict, all on one small example: a check fails on a wrong change, the fix passes the same check, a missing check fails closed, and a passing check sits beside a claim nothing tested. Every output on the page comes from a [recorded run](examples/verify-first-trial/tutorial-run-2026-11-25.md); nothing calls a model.
2. Try it on your own change. Requirements: Python 3.11+, released Harnessie, and a usable sandbox on macOS (Seatbelt) or Linux (bubblewrap, firejail or docker). WSL2 follows Linux support; bare Windows has no supported shell sandbox. Installation reaches PyPI and writes locally. The trial below makes no model calls and denies the check network access by default. No project scaffold, workflow file or model configuration is needed.

Literal
```bash
pipx install harnessie               # or: pip install harnessie / uv tool install harnessie
```

Write a short Markdown criteria file describing what the change is supposed to do, and pick one check that already exercises it: the project's test command, a linter or a build. Then:

Replace: WORKSPACE_PATH -> absolute path to the existing workspace to inspect.
Replace: CLAIMS_PATH -> absolute path to your reviewed Markdown criteria file.
Replace: CHECK_COMMAND -> the check command, run from WORKSPACE_PATH, for example `python3 -m pytest -q` or `npm test`.
Replace: REPORT_PATH -> a new directory for this trial's report, outside the inspected workspace.

Customize
```bash
harnessie verify --workspace "WORKSPACE_PATH" --criteria "CLAIMS_PATH" --check "CHECK_COMMAND" --report-dir "REPORT_PATH" --no-verifier
```

`--check` is repeatable. The report lands in REPORT_PATH as `report.md`, with `events.jsonl` and the captured check output under `proofs/`.

Important limit: `--no-verifier` reads and fingerprints the criteria but does not interpret or verify each written claim. The verdict rests on the supplied checks alone, so a green check can coexist with claims nothing tested.

3. Go wider. New to terminals and YAML: the [quickstart](docs/quickstart.md) assumes no git or shell fluency. Ready for the full harness, with workers, budgets and an audit log: [getting started](docs/getting-started.md), which begins with `harnessie init my-project`.
4. Look things up in the [user guide](docs/GUIDE.md): concepts, CLI, workflow authoring, brain configuration, ownership, governance and the halt-recovery table.

Releases, with notes and verified build assets: https://github.com/snapsynapse/harnessie/releases

## What the verdict means

| Outcome | Checks-only behavior | Next step |
|---|---|---|
| VERIFIED, exit 0 | At least one check ran and every supplied check passed | Inspect the checks and report; assess remaining claims separately |
| FAILED, exit 1 | A supplied check executed and failed | Inspect the proof and correct the artifact, keeping the original check |
| CANNOT VERIFY, exit 2 | Checks were blocked, or no check was supplied | Fix the environment or supply evidence; never treat this as a pass |

Model-backed runs and v1 evidence bundles add claim-level verdicts (reproduced, refuted, not verifiable) and aggregate them into the same exit codes; [docs/GUIDE.md](docs/GUIDE.md) defines that contract. Do not read claim-level meaning into a checks-only report.

## Add a verifier model (optional)

Drop `--no-verifier` and point `--models` at a models file to have an independent fresh-context verifier inspect the artifact against each claim after the checks pass. That sends the supplied artifacts to the endpoint you configure and may incur charges; the checks-only trial above did neither. See [docs/GUIDE.md](docs/GUIDE.md) for standalone configuration, [docs/ringer.md](docs/ringer.md) for the shared exit contract, and [Harnessie Verify on the Marketplace](https://github.com/marketplace/actions/harnessie-verify) for the separately versioned GitHub Action, which needs its own endpoint and model settings.

## Gate pull requests

To gate pull requests on claim-by-claim verification without installing anything locally, the standalone verifier also ships as a GitHub Action: [Harnessie Verify on the Marketplace](https://github.com/marketplace/actions/harnessie-verify). Harnessie 1.2.0 accepts raw criteria or a v1 evidence bundle that binds stable claim IDs to an exact Git state, content-addressed proofs, and recorded deterministic checks. Its structured verdicts distinguish reproduced, refuted, and not-verifiable claims before the exit code gates the merge. The Action's separately released pin is reported in [NEXT.md](NEXT.md).

## The full harness

When the work needs more than a verifier, Harnessie is a brain-agnostic multi-agent harness. It adds swappable workers, consent, kernel-enforced file ownership for child processes, human-arbitrated decisions, cost routing, memory provenance, and one hash-chained operator-and-agent audit timeline.

Harnessie is built to be the safest and easiest first AI harness for people. "Safest" is not a slogan here; it is a set of checkable properties, each listed in the [threat model](docs/threat-model.md) beside the code that enforces it and the test that proves it: guarantees live in code, not prompts ([GOVERNANCE.md](GOVERNANCE.md)); every control that cannot be enforced fails closed instead of running unenforced; nothing ships on an agent's say-so (independent fresh-context verifiers gate every side-effecting phase); an OS sandbox confines shell work; an eight-layer prompt-injection defense with a written threat model ([SECURITY.md](SECURITY.md)) covers the rest; and a hash-chained audit log records every agent and operator action in one timeline where an edited, deleted or reordered interior event breaks the chain (the final event and suffix truncation need an externally held digest; see [SECURITY.md](SECURITY.md)). If you find a way to break any of these claims, that is a bug report we want. "Easiest" means the person running it does not need to be a developer: runs carry declared token and dollar ceilings, every halt is a named condition with one plain operator action, and disagreement between agents becomes a human decision, never a silent merge.

The operating thesis: the harness structure carries the quality floor, the model carries the ceiling. Run it with Claude Fable 5 as the orchestrator and it exploits effort dials, long autonomous turns, and verifier subagents. Swap the workers (or everything) for Haiku, GLM, Qwen, or any OpenAI-compatible local endpoint by editing one YAML file, and the gates, jails, budgets, and retry ladders keep output honest.

## Harnessie's Golden Rule for agent work

Read together. Write only what you own.

Shared context helps agents collaborate; shared write authority lets them silently erase one another's work. Harnessie's [ownership lanes](docs/agent-file-ownership.md) turn the rule into a checkable workflow contract: direct cross-lane writes are refused, child processes receive agent-specific read-only overlays, and overlapping declared writes in a parallel group refuse before dispatch. An agent that needs another agent's file changed records a `request_change` instead of overwriting it. Collaborative lanes remain an explicit operator-chosen exception, and operator-trusted in-process plugins remain outside child-process lane confinement.

Shipped in 1.1.0, `harnessie ownership PATH --agent AGENT [--json]` explains a write decision without mutating the ledger. The [executable ownership-collision proof](examples/ownership-collision/README.md) attempts a real cross-agent overwrite through the built-in tool registry and passes only when the denial preserves the original artifact.

Beneath that thesis sit five engineering habits, each proven separately in the author's other tools and standards before it landed here as code: deterministic checks run before any model judgment (the gate order in [docs/GUIDE.md](docs/GUIDE.md)); evaluation comes before implementation — a governance mechanic without a red-then-green scenario pair does not merge ([EVALS.md](EVALS.md)); remembered facts carry verified and verify-by dates and expire visibly, never silently ([GOVERNANCE.md](GOVERNANCE.md)); every agent and operator action lands in one hash-chained timeline that detects interior edits ([docs/threat-model.md](docs/threat-model.md) states the tail limit); and any control that cannot be enforced fails closed rather than running unenforced ([SECURITY.md](SECURITY.md)). The same habits produced the standards Harnessie adopts — [Turnfile](https://turnfile.work/), [AIDR](https://aidr.work/), [Graceful Boundaries](https://gracefulboundaries.dev/) — which is why they fit together.

## Develop on Harnessie itself

Developing on the harness itself, install from source. The `read -rs` line waits silently: paste the API key, which is not shown, and press Return. Reading it this way keeps the key out of shell history.

Replace: RUN_ID -> the run id that the `run` command prints.

Customize
```bash
pip install -e ".[dev]"
python3 -m pytest -q                 # mock brain, no network
python3 -m harness.cli eval          # deterministic eval scorecard
python3 -m harness.cli validate      # schemas + cross-document references, no run
python3 -m harness.cli verify-manifest
python3 -m harness.cli verify-inward-manifest
read -rs ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY   # or point tiers at a local endpoint
python3 -m harness.cli run workflows/build-and-verify.yaml --goal "a CLI todo app with tests"
python3 -m harness.cli report RUN_ID
python3 -m harness.cli audit RUN_ID     # verify the hash chain + governance timeline
```

The shipped worker declares `phase_type: artifact-builder`. Its first exact contract runs and verifies in an ignored `.maiden/` staged clone, then stops before changing the target. Inspect the path named in the report, approve with `harnessie approve-maiden <run_id> implement`, and resume the original workflow. Any later contract change triggers another maiden voyage.

Worked examples: [policy compliance](examples/policy-compliance/README.md) exercises a complete model-backed workflow; [ownership collision](examples/ownership-collision/README.md) proves cross-agent overwrite denial without a model or network; [Harbor verifier](examples/harbor-verifier/README.md) and [Harbor agent](examples/harbor-agent/README.md) run Harnessie on either side of a Harbor trial.

## Documentation

Grouped by what each page is for: tutorials teach by doing, how-to guides solve one task, reference pages are for looking things up, and explanations say why.

Tutorials
- [docs/tutorial.md](docs/tutorial.md): catch a wrong change before you accept it. One recorded example, six verdicts, no model calls.
- [docs/quickstart.md](docs/quickstart.md): the gentlest path for someone who has never cloned a repo or written YAML, assuming no git or shell fluency, with a glossary and an honest Windows/WSL2 page.
- [docs/getting-started.md](docs/getting-started.md): the path from install to a first real run and reading the evidence.

How-to guides
- [Add a local model verifier](docs/GUIDE.md#add-a-local-model-verifier) to check what two passing tests can tell us about a missing blog router.
- [Gate pull requests with Harnessie Verify](docs/GUIDE.md#gate-pull-requests-with-harnessie-verify) and tell a verified change from an advisory pass.
- [docs/ringer.md](docs/ringer.md): the Ringer adoption path, including the shared exit-code contract and a recipe for verifying agent-produced changes.

Reference
- [docs/GUIDE.md](docs/GUIDE.md): the complete user guide, concepts through extension, including workflow authoring, brain configuration, ownership, governance, and the halt-recovery table.
- [PLUGIN_CONTRACT.md](PLUGIN_CONTRACT.md): the versioned, opt-in tool extension contract and its explicit in-process trust boundary.
- [SCHEMA_COMPATIBILITY.md](SCHEMA_COMPATIBILITY.md): the six operator-authored contracts frozen at schema version 1, and how they may change.
- [assistant-guide.txt](assistant-guide.txt): a bounded, human-verifiable guide for an assistant reviewing a Harnessie checkout before you authorize a run or export. Hosted verification for the 1.7.0 candidate guide is pending. The 1.6.0 guide earned [hosted Level 3 under profile 2.0.0](audits/release-1.6.0/guidecheck-postpublication.json) with zero blockers. Its served bytes, sidecar, DNS and signed tag matched in separate checks; the hosted verifier reports those anchors as unverified and does not award Level 4. The prior 1.5.0 guide earned [hosted Level 4 under profile 2.0.0](audits/release-1.5.0/guidecheck-prepublication.json) on 2026-10-06 with zero blocking findings and a qualifying DNS anchor; that receipt covers only the earlier bytes. The [1.4.1 receipt](audits/release-1.4.1/guidecheck-prepublication.json) and the [1.3.1 receipt](audits/release-1.3.1/guidecheck-prepublication.json) are historical evidence for their own bytes. Conformance does not establish software safety.
- [docs/agents.json](docs/agents.json), [docs/api/v1/index.json](docs/api/v1/index.json), [docs/changelog.json](docs/changelog.json), and [docs/.well-known/security.txt](docs/.well-known/security.txt): machine-readable capability, local CLI, release-history, and private security-report handoffs. The declarations explicitly do not advertise a hosted API, service, or MCP server.

Explanation
- [docs/agent-file-ownership.md](docs/agent-file-ownership.md): Harnessie's Golden Rule for agent work, the ownership-lane mechanics beneath it, explicit boundaries, and the tests that make the claim falsifiable.
- [docs/ladder.md](docs/ladder.md): the operating-mode ladder, with shipped, partial, unshipped and experimental states kept apart.
- [docs/threat-model.md](docs/threat-model.md): each safety property beside the failure mode it addresses, the code that enforces it and the test that proves it.
- [docs/compare.md](docs/compare.md): where Harnessie fits among agent frameworks and guardrail tools, and when to use something else.
- [docs/brains.md](docs/brains.md): the brain-agnostic receipt, the models actually run under the harness with a link to the record that proves each.

The engineering references below (ARCHITECTURE, GOVERNANCE, SECURITY, ROADMAP) sit at the repo root; the user-facing guides live under `docs/`.

## Layout

```text
harness/            the runtime: models/ tools/ loop verify routing memory state roles quarantine
                    sandbox blast-radius inward-manifest maiden ownership adversarial audit
                    runner cli events
agents/             role prompts (markdown): orchestrator.md, workers/, verifiers/
workflows/          declared phase sequences (YAML) with per-phase gates, task classes, and
                    adversarial contested phases (mode: adversarial)
config/models.yaml  model tiers, routing table, budgets: the ONLY file to edit to swap brains
OWNERSHIP.yaml      ownership lanes + first-writer auto-claims; operator-owned, agents cannot reach it
INWARD_MANIFEST.yaml hash pins for shipped prompts, YAML configs, and ownership policy
decisions/          the repo's own AIDR decision records (AIDR-0001 = v0.2 direction,
                    AIDR-0002 = v0.3 direction; both human-arbitrated 2026-07-06
                    with independent positions from four providers)
memory/             project memory: MEMORY.md index + facts/ (stamped provenance, verify_by
                    expiry) + archive/ (expired facts; nothing deletes) — maintained by
                    workflows/memory-triage.yaml under approval gates
examples/           model-backed policy-compliance example + zero-model ownership proof
runs/               per-run journal.jsonl (resume ledger) + events.jsonl (hash-chained audit)
                    + proofs/ + decisions/ (contested-phase records) (gitignored)
evals/              deterministic scorecards over mock-brain golden/risky/recovery scenarios
docs/MANIFEST.yaml  trust-bundle integrity manifest for machine-readable public artifacts
tests/              the done-tests for every subsystem
docs/               the live served tree (harnessie.com via GitHub Pages): landing page, generated
                    HTML docs, public machine handoffs, and the .well-known/ trust files
*.md at root        ARCHITECTURE, GOVERNANCE, SECURITY, ROADMAP, IMPLEMENTATION_PLAN, PROMPTS, EVALS, NEXT,
                    plus INTENT (9-section standard), CHANGELOG, README,
                    LICENSE (Apache-2.0) + NOTICE; source-verification.json is the build provenance data
```

Dogfooding this repo under Claude Code uses a local `.claude/` (subagent defs, a `/run-workflow` command, a pytest hook). Per repo convention `.claude/` is gitignored, so it does not ship; the canonical role prompts it wraps live in `agents/`, and the CLI is the primary interface.

## More capabilities

- Offline run observation: `harnessie observe RUN_ID` writes cited summaries of an existing run without model calls. In the 1.7.0 candidate, `--observe` on `run` and `resume` writes the same summary when the run completes or halts. See [OBSERVER.md](OBSERVER.md).
- Harbor and OpenEnv interoperability: harness identity on every result, tool-contract metrics, ATIF-v1.7 export with `harnessie atif`, and Harnessie on either side of a Harbor trial. See [the user guide](docs/GUIDE.md#harbor-and-openenv-interoperability).
- Offline AIDR export: `harnessie export-aidr` writes an open contested decision as an AIDR record without model calls. See [AIDR_EXPORT.md](AIDR_EXPORT.md).

## Requirements

Python 3.11+, PyYAML, and the Python JSON Schema validator are installed automatically by any install path above. The model adapters remain stdlib-only and need no vendor SDK. The OS sandbox uses native macOS `sandbox-exec` when it can actually apply a Seatbelt profile; on Linux it uses bubblewrap, firejail, or docker (in that order of preference). Every backend is admitted only after a startup smoke test proves it can confine here; a present-but-unusable backend, and any platform with none (Windows), fails closed so shell-using workflows are blocked rather than run unconfined (see [SECURITY.md](SECURITY.md)).

Live provider scorecards are opt-in and never part of the default no-network suite. With credentials and a local OpenAI-compatible endpoint on port 11434 (Ollama's default) configured, run:

Literal
```bash
HARNESSIE_LIVE=1 \
HARNESSIE_OPENAI_COMPAT_BASE_URL=http://localhost:11434/v1 \
python3 -m harness.cli eval --live
```
Without `HARNESSIE_LIVE=1` or provider configuration, the live scorecard reports explicit `SKIP` rows and exits cleanly.

## Design in one breath

Goal enters, orchestrator (frontier, high effort) decomposes it into task packets with acceptance criteria and out-of-scope fences; task packets are offers, and workers consent (or decline with a counter-proposal) before side-effecting tools unlock; workers (cheap tiers) execute inside a jailed workspace with allowlisted tools, owning the files they create and never each other's; every worker phase exits through a gate that runs deterministic checks first, then an independent fresh-context verifier that never sees the worker's reasoning and fails closed; contested decisions fan out to an adversarial panel whose positions, objections, and dissent land in a decision record only a human may arbitrate; failures reformulate the task with evidence and escalate effort-then-tier before halting for a human; everything is journaled, budgeted, resumable, hash-chain audited, and leaves proof artifacts on disk.

For long runs, approval-gated tools can be authorized by a small headless policy file, for example `approvals.yaml`:

Replace: expire_fact, triage and deploy -> the tool and phase names from your own workflow.

Customize
```yaml
allow:
  - tool: expire_fact
    phase: triage
deny:
  - tool: deploy
```
Run with `--approval-policy approvals.yaml`, or use `--approve-interactive` to prompt on a TTY. Independent phases can fan out by sharing a `parallel:` label; each runs under `workspace/.phases/<phase>` and gates independently before later phases see its report.

Optional extra review can use local OpenAI-compatible endpoints such as Ollama or CLI fan-out across agents. That is useful evidence, especially for patches touching orchestration, but it does not replace the deterministic suite: `pytest`, `harnessie eval`, manifest verification, and scrub/audit checks remain the proof surface.

Full rationale and the verified source-to-decision map: [ARCHITECTURE.md](ARCHITECTURE.md). Governance layer (consent, ownership, contest, audit): [GOVERNANCE.md](GOVERNANCE.md). Prompt-injection and secret-handling model: [SECURITY.md](SECURITY.md). The "safest" claim as a falsifiable table, each row citing enforcing code and its test, versus prevailing harness patterns: [docs/threat-model.md](docs/threat-model.md). What comes next and platform support: [ROADMAP.md](ROADMAP.md).

## What governs a run

A run's behavior is not in one file; each decision has one owner. To predict or change what a run will do, edit the owner, not the prompt:

| Decision | Governed by |
|---|---|
| Which model runs each task class, and how to swap brains | `config/models.yaml` (tiers + routing table) |
| Token and dollar ceilings, effort per task class | `config/models.yaml` (budget + routing) |
| Which phases run, in what order, with which gates and verifiers | the workflow YAML in `workflows/` |
| Which files each agent may write | `OWNERSHIP.yaml` (lanes + first-writer claims) |
| Stable authoring schemas and compatibility rules | `SCHEMA_COMPATIBILITY.md` and `harness/schemas/v1/` |
| What each role may do (tools, shell allowlist, approval) | the tool registry (`harness/tools/builtin.py`) + role prompts in `agents/` |

## When a run halts

Silence is never success: every run ends in a named stop condition, and each maps to one operator action. Resume with `harnessie resume <run_id> <same workflow> --goal ...`; it re-runs only phases that did not pass, so fixing the cause and resuming is safe.

| Stop condition | What it means | What to do |
|---|---|---|
| `complete` / phase `passed` | task done, gate satisfied | nothing; the next phase proceeds |
| `declined` | the worker declined the offered task packet | read the counter-proposal in the report; revise the packet or accept the objection, then re-run |
| `needs_human` | a gate's checks or verifier failed after the retry ladder exhausted | read the proof artifacts under `runs/<id>/proofs/` and the report; fix the task or the acceptance criteria; re-run |
| `needs_arbitration` | a contested phase produced dissent | open `runs/<id>/decisions/DR-<phase>.md`, record your arbitration decision in it, then re-run (resume keys on that record) |
| `stuck` | the model repeated an identical failing or refused call | inspect the refusal (`harnessie audit <id>`); fix the tool grant, allowlist, or task; re-run |
| `budget` | the run hit its token or dollar ceiling | raise the ceiling in `config/models.yaml` or narrow the goal; re-run |
| `max_steps` | the loop hit its step ceiling without completing | raise `max_steps` for the phase or simplify the task |
| `model_error` | the provider errored twice in a row | check the endpoint and API key; re-run |
| `no_action` | the model produced no tool call even after a nudge | usually a role-prompt or model-fit issue; check the role prompt in `agents/` |

## Built on open standards

Harnessie's governance mechanics are code-enforced imports of two open, vendor-neutral standards, and the design philosophy beneath both:

- [Turnfile](https://turnfile.work/): consent-based coordination, ownership lanes, authority order, and bounded rebuttal became the task-packet offer contract, `OWNERSHIP.yaml`, and the objection rounds in contested phases.
- [AIDR](https://aidr.work/): the decision-record lifecycle, preserved dissent, human-only arbitration, and structurally earned claims became the contested-phase records in `decisions/` and `runs/<id>/decisions/`. This repo dogfoods AIDR for its own direction decisions.
- [The Aggregated Intelligence tenets](https://paice.foundation/papers/aggregated-intelligence-tenets.html): intelligence lives in the arrangement, not the node; disagreement is the engine, not the exhaust; independence before influence; consensus is evidence, never authority; authority is human because accountability is human. The full tenet-to-mechanism mapping is [GOVERNANCE.md](GOVERNANCE.md) §7.

These are lesson imports, not conformance claims: Harnessie asserts no Turnfile or AIDR conformance. If the harness makes you ask why its rules work, those standards are the answer.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, the eval-first change discipline, and how consequential decisions are recorded. Bug and feature templates live under [.github/](.github/).

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE) (copyright Snap Synapse LLC; trademark and PAICE.work PBC spec/code carveouts).
