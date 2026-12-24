# Harnessie user guide

The complete guide to running, configuring, and extending Harnessie. If you are new, read [Getting started](getting-started.md) first; it gets you to a green run in five minutes. This guide is the reference behind it.

## Contents

- [What Harnessie is](#what-harnessie-is)
- [Core concepts](#core-concepts)
- [Installation and requirements](#installation-and-requirements)
- [The CLI](#the-cli)
- [Offline AIDR export](#offline-aidr-export)
- [What governs a run](#what-governs-a-run)
- [Writing a workflow](#writing-a-workflow)
- [Add a local model verifier](#add-a-local-model-verifier)
- [Gate pull requests with Harnessie Verify](#gate-pull-requests-with-harnessie-verify)
- [Configuring brains](#configuring-brains)
- [Cascade routing and the sovereign tier](#cascade-routing-and-the-sovereign-tier)
- [The containment boundary](#the-containment-boundary)
- [Ownership lanes](#ownership-lanes)
- [Governance: consent, contests, and arbitration](#governance-consent-contests-and-arbitration)
- [When a run halts](#when-a-run-halts)
- [Security model](#security-model)
- [Extending the harness](#extending-the-harness)
- [Harbor and OpenEnv interoperability](#harbor-and-openenv-interoperability)
- [Evaluation](#evaluation)
- [FAQ](#faq)

## What Harnessie is

Harnessie is a brain-agnostic multi-agent harness for getting reliable work out of language models. A goal enters. An orchestrator (a capable model at high effort) decomposes it into task packets with acceptance criteria and out-of-scope fences. Workers (cheaper models) execute those packets inside a jailed workspace with allowlisted tools, owning the files they create. Every worker phase exits through a gate that runs deterministic checks first, then an independent fresh-context verifier that never sees the worker's reasoning and fails closed. Contested decisions fan out to an adversarial panel whose positions and objections land in a decision record only a human may arbitrate. Everything is journaled, budgeted, resumable, and hash-chain audited.

The operating thesis: the harness structure carries the quality floor, the model carries the ceiling. The gates, jails, budgets, ownership rules, and retry ladders keep output honest no matter which model you run underneath them. That is what "brain-agnostic" means here, and it is a testable claim, not a slogan: a model earns its place in a tier by passing a scorecard.

## Core concepts

Roles. There are three role kinds. The orchestrator decomposes and integrates. Workers execute task packets and own their files. Verifiers judge a phase's output in fresh context and can only fail it closed. Each role is a prompt file in `agents/` plus machine-owned boundary text the harness appends so no prompt can opt out of policy.

Phases. A workflow is an ordered list of phases. Each phase runs one role against one task and, for worker phases, exits through a gate. Prior phases' reports are available to later phases through `{phase_name}` placeholders in the task template.

Task packets and consent. A task packet is an offer, not a command. Before any side-effecting tool unlocks, a worker must call `accept_task`, or it can `decline_task` with a reason and an optional counter-proposal. Declining is a first-class, non-punished outcome.

Gates. A gate runs the phase's deterministic checks (shell commands that must exit 0), then an independent verifier in fresh context. The verifier never sees the worker's reasoning, only the task and the artifacts. If either fails, the phase does not pass.

Routing and budget. Task classes map to model tiers and effort levels in config. The orchestrator does not pick its own model; routing is config, not model self-assessment. A run has a token and dollar budget; hitting it stops the run cleanly.

Memory. Project memory is a set of dated, provenance-stamped facts under `memory/`, maintained under approval gates. Nothing is deleted; expired facts move to an archive.

Audit. Every run writes a hash-chained event log. `harnessie audit` re-verifies the chain and renders one composite timeline of agent and operator actions.

Export. `harnessie atif <run_id>` (or a directory holding `events.jsonl`, such as a verify report) writes that same log as an ATIF-v1.7 `trajectory.json`, Harbor's trajectory interchange format, so an independent capture of the run can be reconciled against the harness's own record call for call. It makes no model calls, refuses a broken chain, an unfinished loop or a step gap, and reports what the log does not hold rather than inventing it: messages and tool arguments are absent by design, and tool results are the 300-character excerpts the log keeps.

## Installation and requirements

Python 3.11 or newer. PyYAML and jsonschema install with Harnessie. Install from PyPI:

```bash
pip install harnessie   # or: pipx install harnessie / uv tool install harnessie
```

GitHub and PyPI publish [Harnessie 1.6.0](../audits/release-1.6.0.md). Homebrew and Verify Action v0.2.5 distribute core 1.6.0 ([release record](../audits/release-1.6.0.md#downstream-distribution)). An in-place Homebrew upgrade in the default prefix remains untested. `atif` requires version 1.5.0 or newer; `export-aidr` requires 1.4.1 or newer. `NEXT.md` records remaining work.

Developing on the harness itself (or wanting the test suite), install from source:

```bash
git clone https://github.com/snapsynapse/harnessie.git
cd harnessie
pip install -e ".[dev]"
```

The model adapters are standard-library only and need no vendor SDK. Shell-using workflows require an OS sandbox: macOS uses native `sandbox-exec` (Seatbelt); Linux uses bubblewrap, firejail, or docker in that order of preference. Every backend is admitted only after a startup smoke test proves it can confine on your host. On any platform with no usable backend (Windows, or a host where the smoke test fails), shell-using workflows fail closed rather than run unconfined. See [Security model](#security-model).

## The CLI

All commands are subcommands of `python3 -m harness.cli` (or `harnessie` once installed). The `--root` flag sets the project root; it defaults to the current directory.

| Command | What it does |
|---|---|
| `run <workflow> --goal "..."` | Run a workflow from a goal. Prints a pre-run cost preview first (LIVE vs MOCK, ceilings, worst case) and refuses a live run with no budget ceiling; ends with a plain-language summary and the run id. Repeat `--plugin NAME` to admit an installed `harnessie.tools.v1` plugin explicitly. In unreleased source after 1.6.0, `--observe` also writes the observer summary when the run completes or halts, without changing the result or exit status. |
| `resume <run_id> <workflow> --goal "..."` | Resume a run from its journal. Re-runs only phases that did not pass. Repeat the original `--plugin NAME` set exactly; name, version, entry-point target, or tool drift refuses before model dispatch. In unreleased source after 1.6.0, `--observe` applies to this attempt only. |
| `report <run_id>` | Plain-language run summary: outcome, per-phase status, and on a halt the one named next action. Since 1.5.0 it names the harness that produced the run (installed version, inward-manifest digest, tool-surface digest) beside the brain. `--raw` appends the raw journal, events, and proof listing. |
| `observe <run_id>` | In 1.3.0, verify an existing local journal snapshot and write cited JSON/Markdown under its observer directory. No model calls or runner integration. Exit 0 means summary production succeeded, including for halted runs; invalid inputs exit 2. See [the observer contract](https://github.com/snapsynapse/harnessie/blob/main/OBSERVER.md). |
| `export-aidr RUN_ID PHASE --output decisions/AIDR-NNNN-short-slug.md --arbiter HUMAN_HANDLE` | Added in 1.4.1: write one supported open phase record to an explicitly named, unused AIDR destination. Requires a declared human arbiter; does not author arbitration. Prints JSON: exit 0 exported, exit 2 refused. See [Offline AIDR export](#offline-aidr-export). |
| `audit <run_id>` | Verify the hash chain and render the governance timeline. Exit 0 clean, 1 broken chain, 2 run not found. |
| `atif RUN_ID_OR_DIR [--out PATH] [--force]` | Added in 1.5.0: export a run's or verify report's hash-chained event log as an ATIF-v1.7 `trajectory.json`, Harbor's trajectory format, so an independent capture can be reconciled against the harness's own record. No model calls. Refuses a broken chain, a loop without `loop_finished`, a step gap, or an existing output without `--force`; exit 0 written, exit 2 refused. Fields the log does not hold are reported as absent, never invented. See the Export paragraph under [Core concepts](#core-concepts). |
| `eval [suite]` | Run the deterministic eval scorecards (optionally one suite YAML). |
| `eval --live` | Run opt-in live provider scorecards; skipped visibly unless `HARNESSIE_LIVE=1` and provider configuration are present. |
| `validate [paths...]` | Validate the six v1 authoring contracts without model calls, network, sandbox admission, run-state creation, or workspace writes. Use `--kind` when validating one document whose filename does not identify its contract. Exit 0 valid, 2 invalid. |
| `ownership <path> --agent <name> [--json]` | Explain the exact ownership-ledger decision for one agent and path relative to `workspace/` without claiming or modifying it. JSON output uses schema version 1. Valid allowed and denied decisions exit 0; invalid paths or ownership documents exit 2. |
| `compare --base REF -- pytest FILE::TEST` | Experimental in 1.6.0. Run one reviewed example against a Git baseline and the working change. Use Seatbelt or bubblewrap with a trusted Python environment. See [supported layouts, guards and receipts](../examples/compare-pytest/README.md). |
| `compare --before DIR --after DIR --check CMD --report-dir DIR` | Run reviewed commands in two prepared, disposable workspaces and save a comparison. Checks can change each workspace. Keep raw commands and output private. |
| `verify <flags>` | Standalone verification of any workspace, no project scaffold required. Harnessie 1.2.0 accepts `--workspace <dir>` with either `--criteria <claims.md>` or `--evidence-bundle <bundle.yaml> --evidence-root <dir>`, plus optional checks, model routing, and report flags. Deterministic checks run sandboxed (network-denied unless `--allow-network`; the verifier agent stays denied regardless), then a read-only fresh-context verifier tests claims against artifacts. Exit 0 is verified, 1 is failed, and 2 is could-not-verify. Single pass, no retry ladder. Adopted via `decisions/AIDR-0006`. |
| `verify-manifest [manifest]` | Verify the trust-bundle manifest. Defaults to `docs/MANIFEST.yaml`. |
| `verify-inward-manifest [manifest]` | Verify the harness input manifest. Defaults to `INWARD_MANIFEST.yaml`; exit 2 on malformed content, hash drift, or incomplete coverage. |
| `approve-maiden <run_id> <phase>` | Promote one verified maiden-voyage proposal after checking the audit chain, staged hashes, and unchanged target. Exit 2 on any drift. |
| `init [path]` | Scaffold a minimal project layout, then run the guided readiness check: Python version, sandbox backend detection, API-key guidance, and a zero-dollar mock run that must be green. `--no-verify` skips the guided check for scripted scaffolding. |

## Offline AIDR export

Use `export-aidr` to export an existing open contested-phase record into the project's existing `decisions/` directory. Supply the run, phase, unused AIDR filename, and human arbiter declaration explicitly. The [export contract](../AIDR_EXPORT.md) provides the command, supported source subset, limits, and refusal details. The [executable example](../examples/aidr-export/README.md), implemented in [demo.py](../examples/aidr-export/demo.py), creates a mock-run record, invokes the installed CLI, checks the output with the pinned AIDR linter, and verifies unchanged source bytes and a still-halted run.

This is an operator-issued file write outside the runner, ownership ledger, and tool registry. An assistant needs authorization for that write; no model calls does not make it read-only. It creates a new destination while leaving source records, event evidence, and workflow state unchanged. It cannot approve a decision or unlock the original run. A declaration of human arbitration responsibility is not identity authentication.

Only a strict subset of generated open records is supported. Arbitration content, decided metadata, ambiguous markup, unresolved evidence, unsafe paths, and destination collisions refuse. The destination retains recorded positions and objections, keeps Arbitration empty, and includes export-time source/evidence hashes. Reported model/provider identities and source independence statements remain reported claims; structural lint does not establish authorship, independent review, or semantic adequacy. Upstream objection truncation remains disclosed and cannot be recovered by export.

The exporter needs supported POSIX file primitives on macOS or Linux and operator-controlled source/destination directories. Unsupported platforms return `unsupported_platform` with exit 2; native Windows export is not implemented. Export itself needs no Node or provider credentials. The example's pinned reference-linter check requires Node separately.

## What governs a run

A run's behavior is not in one file. Each decision has exactly one owner. To predict or change what a run does, edit the owner, not the prompt.

| Decision | Governed by |
|---|---|
| Which model runs each task class, and how to swap brains | `config/models.yaml` (tiers, fallbacks, routing table) |
| Token and dollar ceilings, effort per task class | `config/models.yaml` (budget plus routing) |
| Containment-aware escalation policy and reserved work classes | `config/cascade.yaml` (opt-in per phase) |
| PII stripping, secret egress halting, rehydration grants | `config/boundary.yaml` (off by default) |
| Which phases run, in what order, with which gates and verifiers | the workflow YAML in `workflows/` |
| Which files each agent may write | `OWNERSHIP.yaml` (lanes plus first-writer claims) |
| Stable schema versions and compatibility | `SCHEMA_COMPATIBILITY.md` plus the served `/schemas/v1/` JSON Schemas |
| What each role may do (tools, shell allowlist, approval) | the tool registry (`harness/tools/builtin.py`) plus role prompts in `agents/` |

## Writing a workflow

A workflow is a YAML file with `schema_version: 1`, a name, a description, and an ordered list of phases. Documents from 0.8 without `schema_version` remain implicit v1 throughout the 1.x line. Here is the built-in `build-and-verify` workflow, annotated.

```yaml
name: build-and-verify
description: Plan a code change, implement it, and gate it on tests plus a verifier.
phases:
  - name: plan
    agent: orchestrator
    task_class: plan          # -> routes to the frontier tier at high effort
    max_steps: 15
    task: |
      Goal from operator: {goal}
      Produce an implementation plan: subtasks with acceptance criteria,
      inputs, and out-of-scope fences. Inspect first; do not write files.
  - name: implement
    phase_type: artifact-builder
    agent: implementer
    task_class: implement
    max_steps: 40
    task: |
      Implement the following plan in the workspace:
      {plan}
    verify:
      max_attempts: 3
      checks:
        - name: tests
          command: pytest -q      # deterministic gate: must exit 0
      verifier: code-verifier     # independent, fresh-context judge
      task_class: verify
      criteria: |
        Every criterion in the plan is met. Tests are meaningful and pass.
        Nothing outside the plan's scope was modified.
  - name: integrate
    agent: orchestrator
    task_class: integrate
    task: |
      Original goal: {goal}
      The implement phase finished with: {implement}
      Write the final operator summary with evidence and follow-ups.
```

Phase fields:

- `name`: the phase id, and the placeholder later phases use to read its report.
- `agent`: the role to run. `orchestrator`, or a worker or verifier defined under `agents/`.
- `task_class`: the routing key. Looked up in `config/models.yaml` to pick tier and effort.
- `task`: the task template. `{goal}` is the operator's goal; `{phase_name}` is a prior phase's report.
- `phase_type`: optional stable label for a worker artifact contract. The complete normalized phase mapping is fingerprinted. A new fingerprint runs and verifies in a staged clone, then halts as `needs_approval` until `approve-maiden` promotes that exact output. Changing any phase behavior requires another maiden voyage. Network-enabled, parallel, and adversarial phases cannot use this field.
- `max_steps`: the loop's step ceiling for this phase.
- `verify`: the gate (worker phases). `checks` are shell commands that must exit 0; `verifier` names an independent judge in `agents/verifiers/`; `max_attempts` bounds the reformulate-and-retry loop; `criteria` is what the verifier judges against.
- `deny_tools`: tools removed from this phase, narrowing the blast radius of untrusted content.
- `allow_network`: opt this phase's sandboxed shell into network access (off by default).
- `inject_memory_status`: prepend a deterministic memory-and-prior-run digest to the task.
- `approve_tools`: operator-recorded pre-approval for approval-gated tools, scoped to this phase.
- `parallel`: phases with the same label and placed consecutively run concurrently in separate workspaces under `workspace/.phases/<phase>`.
- `writes`: optional static write declaration for a parallel phase. An exact path such as `reports/result.json` declares one file; a trailing slash such as `dist/` declares that directory and all descendants. Globs, absolute paths, traversal, backslashes, and ambiguous path segments are rejected. Once one phase in a parallel group uses `writes`, every phase in that group must declare it; `writes: []` is the explicit read-only form. Invalid or overlapping declarations refuse the entire group before workspace creation or model dispatch. Groups with no `writes` key retain the 0.7 behavior.
- `blast_radius`: optional artifact-volume ceilings with any of `max_files_touched`, `max_edits_applied`, and `max_bytes_written`, each a non-negative integer. The same mapping at workflow top level caps aggregate run volume. Counts are cumulative: unique changed paths consume files touched; every changed path in an accepted operation consumes an edit, so rewriting one file counts again; bytes count the resulting content of changed files. `write_file`, `run_shell`, and deterministic checks are measured. A breach restores the exact pre-operation workspace, emits `blast_radius_exceeded` with the count and limit, and halts without retry. Invalid fields refuse before model dispatch. With no declaration, behavior is unchanged.

Prior-phase reports are treated as untrusted model output: before substitution they pass through the same quarantine filter that scans tool results, so injection attempts inside a report are fenced as data rather than followed. The operator's `goal` is never fenced.

Harness input integrity. When `INWARD_MANIFEST.yaml` is present, Harnessie verifies all shipped role prompts, YAML configs, and the static policy portion of `OWNERSHIP.yaml` before model dispatch. Auto-maintained first-writer claims are excluded. Exact coverage means adding a new file under those surfaces without pinning it is also divergence. The shipped `on_divergence: refuse` policy halts with `needs_human`; `record` emits an audited divergence and continues for intentional local development. Clean runs emit `inward_manifest_verified`, and `workflow_start` records the selected workflow's SHA-256. A missing manifest preserves legacy downstream behavior. A present malformed manifest fails closed.

Maiden voyages. The shipped build workflow marks its worker with `phase_type: artifact-builder`. On the first run, Harnessie clones the current workspace into the ignored `.maiden/` runtime directory, runs the worker and its gate there, disables network and non-workspace mutation, and leaves the target unchanged. Only hashed proposal metadata enters `runs/`. A green proposal halts as `needs_approval`. Inspect the staged directory named in the report, run `harnessie approve-maiden <run_id> <phase>`, then resume the original run. Promotion refuses if either side changed after verification. Approval is stored in the hash-chained run history; the exact fingerprint writes normally in future runs, while any phase-contract edit requires a new maiden voyage.

Parallel workspace isolation does not suspend declared ownership. Operator-owned paths remain unwritable, agent lanes remain exclusive to the named agent, and collaborative lanes remain shared. First-writer auto-claims are not shared between phase workspaces because two equal relative names identify physically separate artifacts; cross-phase collision prevention is the static `writes` preflight when a workflow opts into it.

Adversarial phases. A phase with `mode: adversarial` runs a panel instead of a single worker. Each `positions` entry is an agent on a task class (choose different task classes to get genuinely different brains, which is what earns the record its independent-positions claim). After `rebuttal_rounds` of objections, `arbitration: convergence` passes only on unanimous agreement with zero open objections; anything else halts as `needs_arbitration` with a decision record. See [Governance](#governance-consent-contests-and-arbitration).

Approval policy. Approval-gated tools deny closed unless authorized. A workflow may use `approve_tools` for phase-local recorded pre-approval, or an operator can pass `--approval-policy approvals.yaml` with `allow` and `deny` lists. Each rule names a `tool` and may name a `phase`; explicit deny wins. `--approve-interactive` prompts on a TTY when no policy rule matches.

Verification options. Start with the offline deterministic path: `pytest`, `harnessie eval`, `harnessie verify-manifest`, and `harnessie verify-inward-manifest`. When a local OpenAI-compatible endpoint such as Ollama is already running, `HARNESSIE_LIVE=1 HARNESSIE_OPENAI_COMPAT_BASE_URL=http://localhost:11434/v1 harnessie eval --live` gives a live-local scorecard without external provider calls. External provider scorecards are attended operations. CLI fan-out, local model review, or a separate model-family review can strengthen a change, but it is review evidence; the merge proof remains the repo's tests, evals, manifests, and audit records.

Evidence bundles are the stronger 1.2.0 adoption contract for PR and agent-work intake. The v1 schema at `harness/schemas/v1/verify-evidence.schema.json` gives every claim a stable ID and binds it to an exact Git revision and dirty state, a content-addressed diff or proof files, and recorded deterministic checks. Preflight rejects missing or unsafe paths, symlink escapes, stale revisions, hash drift, and unknown bindings before checks or model dispatch. The verifier reads admitted proof files through a quarantined read-only tool. Its structured result classifies each required claim as `reproduced`, `refuted`, or `not_verifiable`; incomplete or unknown claim coverage cannot verify rather than silently passing or failing. The separately released Verify Action must advertise a 1.2.0 core pin before users assume this form is available there.

## Add a local model verifier

A developer says the blog uses a new URL formatter. Two unit tests pass. Can we tell whether the blog actually calls it?

This example adds [three written claims](../examples/verify-first-trial/local-verifier/claims.md) to the [first trial](../examples/verify-first-trial/README.md). The first two name exact input and output pairs. The third says the blog routes post URLs through `slugify`. The workspace contains only the formatter and its tests. A missing router leaves the third claim unresolved. It does not prove the claim false.

### Run the offline controls

Start at the root of a Harnessie source checkout with Python 3.11 or newer, the project dependencies and a usable shell sandbox. The recorded verifier also used `pytest` from the shell path. Use the same shell for each step. The [example launcher](../examples/verify-first-trial/local-verifier/run.py) creates disposable copies and refuses to reuse an output directory. The first command intentionally returns 1. Run it in an interactive shell with exit-on-error disabled.

Literal
```bash
trial="$(mktemp -d)"
demo=examples/verify-first-trial/local-verifier/run.py
python3 "$demo" broken "$trial/broken"
echo "exit=$?"
```
The defective formatter keeps punctuation. Harnessie stops before the mock verifier gets a turn. Here is the recorded result with the temporary path shortened.
```text
FAILED: .../broken/report/report.md
Recorded model turns: 0
exit=1
```
In `broken/report/report.md` under the temporary directory, look for this assertion.
```text
AssertionError: 'ready,-set:-go!' != 'ready-set-go'
```
Run the same tests against the corrected formatter with the verifier disabled.

Literal
```bash
python3 "$demo" fixed "$trial/fixed"
echo "exit=$?"
```
Recorded on macOS with Seatbelt and Harnessie 1.6.0 on December 13, 2026. The temporary directory is shortened below.
```text
All supplied checks passed. Written claims were not assessed.
.../fixed/report/report.md
Recorded model turns: 0
exit=0
```
Both cases use `python3 -B -m unittest -q test_slug`. The corrected version passes because the tests reproduce the first two examples. Neither test invokes a router.

### Ask a local verifier to inspect the same files

This step runs inference. Use a trusted local Ollama server with `qwen4:35b-a3b-nvfp4` already installed and tool calling available. Check the installed tag and current workload first. Stop if the model is absent, cloud-backed or busy. The recorded model occupied 35 GB on disk.

Literal
```bash
ollama list
ollama ps
```
The launcher writes a separate `models.yaml` under the live output directory and passes `--models`, `--tier local` and `--max-steps 8` to `harnessie verify`. It takes only the stock loopback address from the checkout configuration. The local tier uses the OpenAI-compatible adapter, no key and no fallback. The checks have network access denied. The verifier itself connects to Ollama on the same machine.

The configuration requests at most 2,048 generated tokens per turn and low reasoning effort. The launcher stops waiting after five minutes. A timeout can leave a partial report and unknown usage. The setting `unmetered: true` is for this unbilled local process only. It allows missing usage counters, so never interpret a missing count as zero.

Literal
```bash
python3 "$demo" live "$trial/live" --model qwen4:35b-a3b-nvfp4
echo "exit=$?"
```
The [recorded run](../examples/verify-first-trial/local-verifier/recorded.json) used local Ollama model ID `3586b16b4539`. The verifier listed the workspace, read both Python files and used two shell tools before submitting its verdict. The example took 46 seconds. Output and timing can vary.
```text
CANNOT VERIFY: .../live/report/report.md
Recorded model turns: 4
C1 reproduced
C2 reproduced
C3 not_verifiable
exit=2
```
The same two tests still passed. The verifier finished its review and found no router source to inspect. That is why the overall result changed.

Inspect `live/report/report.md`, `live/report/events.jsonl` and the saved proofs. Look for an actual inspection of the files and a judgment for each of C1, C2 and C3. A model can overlook a claim in plain Markdown. Use a [v1 evidence bundle](../harness/schemas/v1/verify-evidence.schema.json) when exact claim IDs and required flags must be enforced.

Check the event log for `loop_finished` with `stop` set to `complete`, the three `claim_verdict` records and `verify_done` with exit 2. A model that fails to finish can also produce exit 2. For Markdown criteria, the trace metrics can show `claim_count: 0` and `claim_coverage_rate: 1.0` because no expected IDs were bound. That rate says nothing about whether all three claims passed.

To resolve C3, supply the router and an integration test that creates a post URL and exercises the formatter. Keep private logs local.

## Gate pull requests with Harnessie Verify

A green job can hide an inconclusive result or even a skipped verification. Check the Action’s `verdict` and `exit-code` together before you decide to merge.

This example uses the same formatter as the [local verifier](#add-a-local-model-verifier). The [claims file](../examples/verify-first-trial/verify-action/claims.md) names only the two examples the tests exercise. It makes no claim about the missing blog router. If the change promises router integration, keep that requirement and supply the missing evidence.

### Prepare the example

Start in a Harnessie checkout. The commands below create a disposable project outside it, with the defective formatter, its two tests, the claims and a [sample workflow](../examples/verify-first-trial/verify-action/verify.yml). They do not create a repository or contact GitHub.

Literal
```bash
src=examples/verify-first-trial
demo_dir="$(mktemp -d)" &&
mkdir -p "$demo_dir/.github/workflows" &&
cp "$src/workspace/slug.py" "$src/workspace/test_slug.py" "$demo_dir/" &&
cp "$src/verify-action/claims.md" "$src/verify-action/models-mock.yaml" "$demo_dir/" &&
cp "$src/verify-action/verify.yml" "$demo_dir/.github/workflows/verify.yml" &&
printf '%s\n' "$demo_dir"
```
Continue only if the setup printed a new directory. Run both tests there. The test process intentionally exits 1. Run these steps in the same interactive shell with exit-on-error disabled.

Literal
```bash
(cd "$demo_dir" && python3 -B -m unittest -q test_slug)
echo "exit=$?"
```
The formatter leaves punctuation in `ready,-set:-go!`. Replace only the implementation and repeat the same test.

Literal
```bash
cp "$src/fix/slug.py" "$demo_dir/slug.py" &&
(cd "$demo_dir" && python3 -B -m unittest -q test_slug)
echo "exit=$?"
```
Both tests now pass with exit 0. That is the test process result. The Action still needs a verifier verdict.

### Read the Action result

For a GitHub trial, copy the prepared directory, including `.github/workflows/verify.yml`, into a disposable demo repository. Restore the defective `workspace/slug.py` from the first trial as the demo’s top-level `slug.py` for the first pull request revision. Then apply `fix/slug.py` on the same branch. Keep `test_slug.py` and `claims.md` unchanged. The sample pins [Verify Action v0.2.4](https://github.com/snapsynapse/harnessie-verify-action/blob/d3fe8ac756cd2d2e968237781d4614cb52c7f55b/action.yml) and uses its core 1.5.1 default. It runs on `pull_request` with read-only repository contents, no staged diff, no report upload and no model credentials. GitHub still downloads the actions and installs Harnessie.

The [mock configuration](../examples/verify-first-trial/verify-action/models-mock.yaml) deliberately supplies no verdict. Expect the fixed version to stop at `CANNOT_VERIFY`. The workflow prints the verdict and raw exit even on failure. It also rejects missing or inconsistent outputs.

| Workspace and verifier | Check | Action verdict | Raw exit | Verify step exit |
|---|---|---|---:|---:|
| Defective, mock | Failed | FAILED | 1 | 1 |
| Corrected, mock, strict | Passed | CANNOT_VERIFY | 2 | 2 |
| Corrected, mock, advisory | Passed | CANNOT_VERIFY | 2 | 0 |
| Corrected, local Qwen, strict | Passed | VERIFIED | 0 | 0 |

These are [recorded local results](../examples/verify-first-trial/verify-action/recorded.json) from the pinned Action’s claims, models and Verify shell steps on macOS with Seatbelt. The local run used an installed copy of core 1.5.1. It did not run GitHub checkout, installation, Linux sandbox setup or artifact upload. For hosted evidence, the [Action’s own PR checks](https://github.com/snapsynapse/harnessie-verify-action/actions/runs/44576169978) assert the expected [failure](https://github.com/snapsynapse/harnessie-verify-action/actions/runs/44576169978/job/135744141008), [strict refusal](https://github.com/snapsynapse/harnessie-verify-action/actions/runs/44576169978/job/135744141160) and [advisory result](https://github.com/snapsynapse/harnessie-verify-action/actions/runs/44576169978/job/135744140969) with mock fixtures. Those jobs pass when the Action behaves as expected.

### Get a genuine verification

For the fourth row, the same two tests passed and a local `qwen4:35b-a3b-nvfp4` verifier inspected the three files. It completed in four turns and reproduced C1 and C2. This run used a local configuration outside the workspace and no API key. These are the first two lines the Verify step wrote to `GITHUB_OUTPUT`.
```text
exit_code=0
verdict=VERIFIED
```
For a runner with its own trusted local model server, supply a reviewed configuration through `models`. The [local verifier example](#add-a-local-model-verifier) uses `--tier local` on the CLI. The Action does not pass that flag. Set `routing.verify.tier` to `local` and `routing.verify.effort` to `low` in the model file instead. The recorded run requested 2,048 generated tokens per turn, with eight turns maximum and a five-minute external timeout. A GitHub-hosted runner cannot reach a laptop through its own loopback address.

For a trusted hosted deployment, replace the mock `models` input with `models-endpoint` and `models-model` for a compatible Chat Completions service. A key, if needed, belongs in the step environment as `HARNESSIE_MODEL_API_KEY`. The [core workflow](../.github/workflows/verify-pr-claims.yml) maps the secret `VERIFIER_API_KEY` to that name. Review the code, endpoint, data exposure and cost before enabling a real provider. Keep secrets away from untrusted pull requests. Never switch to `pull_request_target` to obtain a secret. See [GitHub’s workflow security guidance](https://docs.github.com/en/actions/reference/security/secure-use).

### Decide what blocks a merge

Keep `fail-on-cannot-verify` set to `true` for a required check. Advisory mode changes only the step result for exit 2 and emits a warning. The missing verdict remains missing. An exit 1 still fails in either mode.

Select the job named `Verify slug formatting` in the repository’s [required status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) only after a real verifier is available. The sample runs a job without changing any branch rules. Check that verification actually ran. In [Harnessie PR #64](https://github.com/snapsynapse/harnessie/actions/runs/49074533817), a configuration check succeeded, but checkout and verification were skipped.

## Configuring brains

`config/models.yaml` is the only file you edit to swap models. It has three sections.

Tiers name model endpoints, ordered cheap to capable (`local`, `cheap`, `mid`, `frontier`). Each tier declares a provider, a model id, the environment variable holding its key (never the key itself), token limits, whether it supports an effort dial, and cost-per-million-token rates for budgeting.

```yaml
tiers:
  frontier:
    provider: anthropic
    model_id: claude-fable-5
    api_key_env: ANTHROPIC_API_KEY
    supports_effort: true
  mid:
    provider: openai-responses
    model_id: gpt-5.6-sol
    base_url: https://api.openai.com/v1
    api_key_env: OPENAI_API_KEY
    supports_effort: true
  local:
    provider: openai-compat
    model_id: qwen3.8:latest
    base_url: http://localhost:11434/v1
    api_key_env: ""          # local endpoints usually need no key
```

Routing maps each task class to a tier and effort. Workflow phases declare a `task_class`; the router resolves it here. This keeps model choice a policy decision, not something a model asserts about itself.

```yaml
routing:
  plan:      { tier: frontier, effort: high }
  implement: { tier: mid,      effort: medium }
  verify:    { tier: mid,      effort: high }
  default:   { tier: mid,      effort: medium }
```

Budget sets the run-wide ceilings:

```yaml
budget:
  max_usd: 10.0
  max_tokens: 2000000
```

Every model turn must carry a usage receipt. If a provider omits token usage, or reports a counter that is not a non-negative integer up to 10^12, the run's spend is unknowable, so a metered run stops at that turn instead of retrying, and its journal refuses resume. Both refusals name the remedy. When a tier is genuinely unbilled, typically a local or self-hosted endpoint that omits usage, mark it explicitly:

```yaml
tiers:
  local:
    provider: openai-compat
    model_id: qwen3.8:latest
    base_url: http://localhost:11434/v1
    unmetered: true          # default false; cost rates must stay 0
```

`unmetered: true` lets a turn with unknown usage continue, and the journal's `budget_charge` record says it was unmetered. Reported tokens still count against `max_tokens`. The schema refuses `unmetered` with a nonzero cost rate on the tier or any of its fallbacks, and fallbacks inherit the flag from their tier. A run stopped for unknown usage cannot be resumed; set the flag and start a new run.

Use `openai-responses` for OpenAI reasoning models that combine reasoning effort with function tools. Use `openai-compat` for Chat Completions endpoints such as Ollama and vLLM. To run everything on a local open-source model, point the task classes you use at the `local` tier and leave the external-provider keys unset. To swap one provider for another, change the tier's `provider`, `model_id`, and `base_url`. Nothing else in the harness changes.

The escalation ladder walks the tier order. When a phase fails its gate, the harness first reformulates the task with the verifier's evidence, then raises effort, then raises tier, before halting for a human. That ladder is why a cheap worker can carry bulk execution safely: a capable verifier and an automatic escalation stand behind it.

## Cascade routing and the sovereign tier

The default ladder above is the whole story unless a phase opts in to a cascade policy. Cascade policies (introduced in 0.7) are declared, containment-aware routing: instead of a fixed `task_class`, a phase names a policy in `config/cascade.yaml` that decides how it climbs. Phases that do not opt in route exactly as before, byte for byte, so this is additive.

A policy declares a tier ladder, which failure reasons climb it, a maximum climb, and what happens when the ladder is exhausted:

```yaml
# config/cascade.yaml
policies:
  cheap-first:
    ladder: [local, mid, frontier]
    escalate_on: [gate_fail, schema_fail]   # what climbs the ladder
    max_climb: 2
    on_exhaust: defer                        # reduce_scope | defer, never silent
  contained-local:
    ladder: [local, sovereign]               # unexposed tiers only
    data_classes: [freeform_sensitive]
    contained: true                          # may never name an exposed tier
reserved:
  - arbitration                              # never reaches any model, at any tier
```

A phase opts in with `cascade: cheap-first` instead of `task_class:`. Three behaviors are worth understanding:

- Sideways before up. A provider refusal or an availability failure (rate limit, overload, error) moves to the tier's next configured `fallbacks:` entry — the same tier, a different provider — never upward. Up-tiering on a refusal would move a contained task onto a more exposed brain, so the harness refuses to. Configure fallbacks under a tier in `config/models.yaml`:

  ```yaml
  tiers:
    mid:
      provider: anthropic
      model_id: claude-sonnet-5
      fallbacks:
        - model_id: some-alternate            # inherits mid's other fields
        - model_id: another
          base_url: https://other-provider/v1
  ```

- Escalation headroom. A climb the policy would allow is refused before dispatch if the remaining budget cannot cover the target tier's worst-case first turn. An escalation can never be the thing that busts your ceiling; when headroom runs out the phase hands to you instead.

- Contained ladders and the sovereign tier. A policy marked `contained: true` may only name unexposed tiers (`local` and `sovereign`). The `sovereign` tier is a fifth slot for any OpenAI-compatible controlled endpoint you operate — self-hosted vLLM, a TEE-hosted deployment, a private cluster — declared like any tier in `config/models.yaml`. It is deliberately off the default escalation walk: nothing auto-escalates into or past a controlled endpoint. Reach it only by naming it in a routing row or a cascade ladder. Work classes listed under `reserved:` never reach any model at all and halt with a named operator action; `arbitration` ships reserved by default.

Every attempt writes a `routing_trace` event (tier, effort, fallback index, model, provider, outcome), so `harnessie audit` shows exactly where each phase ran and why it moved.

## The containment boundary

The containment boundary (0.7) keeps sensitive data from leaving the harness. It is off by default; enable it in `config/boundary.yaml`:

```yaml
# config/boundary.yaml
enabled: true
include_contextual: false        # keyword-anchored kinds (routing #, DOB, bank acct)
rehydration_grants: config/rehydration-grants.yaml
```

With it on, the harness makes a specific, bounded claim — a per-data-class coverage table, not "we catch everything":

- Structured PII (emails, phone numbers, SSNs, and a multilingual set of national IDs) is stripped to stable placeholders like `[EMAIL_1]` before any content reaches a model — at the goal, at every phase task, and at every tool result. The model only ever sees placeholders, and no run artifact (events, journal, reports, workspace) carries a raw value. The filter is regex over text with no model in its path, so it cannot be talked into leaking.
- Secrets (credential-shaped strings) are stricter: they are never placed in the map and never rehydrated, and a secret reaching an egress payload halts the run immediately (`secret_egress`), reporting the kind label only, never the value. There is no warn mode.
- Unstructured free-text PII is explicitly not caught by the filter — a regex cannot reliably find a sensitive fact written in prose. This is covered instead by contained routing: give the phase a `contained: true` cascade policy and a data class, and the task never egresses past your `local`/`sovereign` tiers. The two halves cover each other: the filter handles what patterns catch, routing handles what they cannot.

The placeholder map (placeholder to original value) is the one place real values live, and it is written outside the run tree, at `.boundary/<run_id>.json` with owner-only permissions. Rehydration — turning placeholders back into values — happens only at the operator boundary, and only for tools you explicitly grant in `rehydration_grants` (the same allow/deny grammar as approval policy, deny-all by default). On resume the map reloads; if it is missing or corrupt, rehydration is disabled fail-closed and the run tells you, rather than guessing.

The boundary was adapted with provenance from PAICE.work PBC production PII code, released under Apache-2.0 (see [NOTICE](../NOTICE)), and adopted through Harnessie's own contested-decision process (`decisions/AIDR-0003` and `AIDR-0004`).

## Ownership lanes

Harnessie's Golden Rule for agent work is: **Read together. Write only what you own.** The rule is the memorable explanation; ownership lanes are the enforcement. See [Agent file ownership](agent-file-ownership.md) for the complete public claim, its boundaries, and a focused proof command.

`OWNERSHIP.yaml` at the project root declares who may write what. It sits outside the workspace jail and no agent can reach it. Three lane kinds:

- Operator lanes are locked to every agent. No agent may write a path in an operator lane, full stop.
- Agent lanes assign glob patterns to a named agent. Only that agent may write matching paths; another agent's write is refused with a `request_change` remedy.
- Collaborative lanes are shared: any agent may write matching paths, and no one exclusively claims them.

Paths not covered by any lane use first-writer-owns: the first agent to write a file claims it, and later cross-agent writes are refused. Claims and denials are logged as events and show up in the audit timeline. An agent that needs a file it does not own calls `request_change` to record the need rather than overwriting.

Ownership also applies to child processes. Before `run_shell` or a deterministic check starts, Harnessie derives a read-only overlay for operator lanes, other-agent lanes, and other agents' first-writer claims. Broad globs are reduced to a conservative literal root, so a pattern such as `frozen/*` protects the complete `frozen/` subtree. Invalid patterns and sandbox backends that cannot prove nested read-only enforcement block child execution fail-closed. Unlisted paths remain available under first-writer semantics. Run `harnessie validate` after editing the ledger.

## Governance: consent, contests, and arbitration

Harnessie treats agent work as governed, not merely executed. Three mechanisms carry that.

Consent. A task packet is an offer. Before side-effecting tools unlock, the worker calls `accept_task`, or `decline_task` with a reason and an optional counter-proposal. A decline ends the phase cleanly and is never punished with a bigger model; escalation is for capability failures, not disagreement. A side-effecting call before acceptance is refused at dispatch with a structured refusal the model can read.

Contested decisions. Some questions are decisions, not artifacts. An adversarial phase runs two or more agents on different brains, each forming an independent position from the workspace evidence, then objecting to each other's. If they converge (unanimous recommendation, zero open objections) the phase passes. Otherwise it halts as `needs_arbitration` and writes an AIDR-style decision record to `runs/<id>/decisions/DR-<phase>.md` capturing each position, the objections, and the dissent.

Arbitration. Only a human arbitrates a contested decision. You open the decision record, write your arbitration into it, and re-run; the run resumes from that record rather than re-running the contest (which would overwrite the recorded dissent). The record carries structurally earned claims: for example, `independent-positions` is earned only when the positions genuinely came from different providers.

Everything above emits events into the hash-chained log. `harnessie audit <run_id>` renders them as one timeline: consents granted and declined, ownership claims and denials, structured refusals, change requests, injection flags, gate verdicts, approval grants and denials, operator arbitration, memory facts saved and expired, and decision records with their earned claims. See [GOVERNANCE.md](../GOVERNANCE.md) for the full model.

## When a run halts

Every run ends in a named stop condition, and each maps to one operator action. Resuming is `harnessie resume <run_id> <workflow> --goal ...`; resume re-runs only phases that did not pass, so fixing the cause and re-running is safe.

| Stop condition | What it means | What to do |
|---|---|---|
| `complete` / phase `passed` | task done, gate satisfied | nothing; the next phase proceeds |
| `declined` | the worker declined the offered task packet | read the counter-proposal in the report; revise the packet or accept the objection, then re-run |
| `needs_human` | a gate's checks or verifier failed after the retry ladder exhausted | read the proofs under `runs/<id>/proofs/` and the report; fix the task or the acceptance criteria; re-run |
| `needs_approval` | a new or changed `phase_type` produced verified staged output | inspect the `.maiden/` path named in the report, run `harnessie approve-maiden <run_id> <phase>`, then resume |
| `needs_arbitration` | a contested phase produced dissent | open `runs/<id>/decisions/DR-<phase>.md`, record your decision, then re-run (resume keys on that record) |
| `stuck` | the model repeated an identical failing or refused call | inspect the refusal via `harnessie audit <id>`; fix the tool grant, allowlist, or task; re-run |
| `budget` | the run hit its token or dollar ceiling | raise the ceiling in `config/models.yaml` or narrow the goal; re-run |
| `max_steps` | the loop hit its step ceiling without completing | raise `max_steps` for the phase or simplify the task |
| `model_error` | the provider errored twice in a row | check the endpoint and API key; re-run |
| `no_action` | the model produced no tool call even after a nudge | usually a role-prompt or model-fit issue; check the role prompt in `agents/` |
| `secret_egress` | the containment boundary caught a secret in an egress payload (the goal or a tool result) | remove the credential from the input or source it from an environment variable; the boundary reports the kind, never the value; re-run |

## Security model

Harnessie's guarantees live in code at the tool and registry layer, so no role prompt can opt out of them. The layers, in brief:

- Role permissions. The registry enforces which role may call which tool at dispatch time. A model never sees a tool its role cannot use, and a disallowed call is refused, not executed.
- Consent lock. Side-effecting tools stay locked until the worker accepts the task.
- Maiden voyage. A newly fingerprinted worker contract writes only to a staged clone until the operator approves the verified snapshot.
- Workspace jail. File tools resolve and confine paths to the workspace subtree; a path escape is refused.
- OS sandbox. Every child command (shell and gate checks) runs in an OS confinement that denies writes outside the workspace, overlays ownership paths denied to the active agent as read-only, and denies network by default. macOS uses Seatbelt; Linux uses bubblewrap or firejail for lane profiles. The Docker fallback handles the base workspace sandbox but refuses protected-lane execution until its configured image can be probe-admitted. No usable profile means shell fails closed.
- Quarantine. Tool results and inter-phase reports are scanned for injection patterns and invisible or bidirectional characters; flagged content is stripped of invisibles and fenced as data-not-instructions before a model sees it.
- Secret handling. Child processes run under a scrubbed environment, so provider keys are never inherited. Shell output is redacted for credential-shaped strings, and writing credential-shaped content into the workspace is refused. Secret detection reports kind labels, never the value.
- Containment boundary (opt-in). When enabled in `config/boundary.yaml`, structured PII is stripped to placeholders before any egress and a secret in an egress payload halts the run; unstructured sensitive data is kept on your controlled tiers by contained routing. See [The containment boundary](#the-containment-boundary).
- Structured refusals. Every denial returns a machine-readable refusal (`error`, `boundary`, `detail`, `why`) and emits an audit event, so refusals are actionable data for the model and legible entries for the operator.

These controls govern workflow execution. The operator-issued [offline AIDR exporter](#offline-aidr-export) writes directly outside the runner and registry, with its own strict input and filesystem checks. The full threat model, the honest limits of each layer, and the per-platform backend table are in [SECURITY.md](../SECURITY.md).

## Extending the harness

Adding a built-in tool. Built-ins are registered with a name, a JSON-schema signature, an effects class (`read`, `write`, or `execute`), the roles allowed to call it, and whether it requires approval. Registration is in `harness/tools/builtin.py`. The effects class and role grant are enforced at dispatch. The built-in grants are a useful template:

| Tool | Roles | Effects |
|---|---|---|
| `read_file`, `list_files`, `task_complete` | orchestrator, worker, verifier | read |
| `run_shell` | worker, verifier | execute |
| `write_file`, `accept_task`, `decline_task`, `save_fact`, `expire_fact`, `request_change` | worker | write or read |

Adding an installed plugin. Harnessie supports exactly one plugin mechanism: Python package entry points in `harnessie.tools.v1`. Installation alone grants nothing. The operator must name each plugin with `--plugin NAME`, and resume requires the same recorded plugin receipts. Admission validates the declaration, prefixes local tools as `PLUGIN__TOOL`, and supplies immutable `plugin:NAME@VERSION` provenance to every result event. Plugin tools enter the normal registry, so roles, consent, approval, effects metadata, and quarantine still mediate their calls.

The plugin import and implementation are operator-trusted in-process code. Registry mediation is not a sandbox and does not prove the implementation honors its declared effects. Harnessie has no untrusted plugin mode. Do not install or admit untrusted code. See [PLUGIN_CONTRACT.md](../PLUGIN_CONTRACT.md) for the package metadata, declaration shape, resume identity, and future out-of-process requirements.

Adding a role. A role is a markdown prompt file plus its kind. Orchestrators live at `agents/orchestrator.md`, workers under `agents/workers/<name>.md`, verifiers under `agents/verifiers/<name>.md`. The harness appends machine-owned boundary text per kind, so the prompt file defines the role's job while policy stays in the harness. Reference the role by file name as a phase's `agent`.

Adding a workflow. Write a new YAML file under `workflows/` following the schema in [Writing a workflow](#writing-a-workflow). Nothing about the harness needs to change; workflows are declared, not coded.

## Harbor and OpenEnv interoperability

Harnessie 1.5.0 names the harness on every result: `harnessie verify` reports, `harnessie report` and a `harness_identity` event carry the installed version, the inward-manifest digest and a digest of the registered tool surface beside the brain's identity. `harness/trace_eval.py` counts tool-contract breaks (registry refusals with `action_unsupported`, `malformed_arguments` or `bad_arguments`) and tool calls per completed task; the live scorecard's `tool_contract` row publishes the count per brain in [docs/brains.md](brains.md), with the first measured local brains recorded in [audits/live-scorecard-2026-10-05/](../audits/live-scorecard-2026-10-05/README.md). `harnessie atif RUN_ID_OR_DIR [--out PATH] [--force]` exports a run's or verify report's hash-chained event log as an ATIF-v1.7 `trajectory.json`, Harbor's trajectory format, with no model calls; it refuses a broken chain, an unfinished loop or a step gap and reports fields the log does not hold as absent rather than inventing them ([acceptance](../audits/atif-export-acceptance-2026-10-05.md)).

The [Harbor verifier example](../examples/harbor-verifier/README.md) runs deterministic checks. The [original Docker trials](../audits/harbor-verifier-acceptance-2026-10-05.md) exercised the 1.5.0 example. The [1.6 source experiment](../audits/d01-consumers-2026-12-12.md) also checks the current report, ordered check events and final proof before scoring.

| Verification result | Strict exit check | Harbor reward in the 1.6 example |
|---|---|---|
| All checks passed with complete evidence, exit 0 | Pass | 1 |
| All checks completed, at least one failed and the proof arrived, exit 1 | Block | 0 |
| A rejection survived a blocked check or incomplete proof delivery, exit 1 | Block | No score |
| Cannot verify, exit 2 | Block | No score |

A strict CI check blocks both exits 1 and 2. The example clears previous rewards before each attempt. A missing or inconsistent report also leaves the trial unscored, even if the process returned zero.

The [Harbor agent example](../examples/harbor-agent/README.md) runs Harnessie's loop on the host with the builtin worker policy unchanged and applies tool effects in the Harbor environment. The [recorded agent trials](../audits/harbor-agent-acceptance-2026-10-05.md) cover one backend and one local model. Token-level ATIF agreement requires an engine that returns token counts.

## Evaluation

Harnessie ships deterministic eval scorecards that run against a mock brain with no network, so behavior is reproducible. `harnessie eval` runs the default suites; pass a suite YAML to run one. Scenarios come in three shapes: golden cases that must pass, risky cases that must fail closed, and recovery cases that must route through the declared ladder. The governance suite scores consent, ownership, contest, and audit behavior specifically, so those guarantees are measured rather than assumed. `harnessie eval --live` is the separate, operator-opted-in provider scorecard; it skips visibly without `HARNESSIE_LIVE=1` and provider configuration. See [EVALS.md](../EVALS.md) for the scenario schema and how to add cases.

## FAQ

Do I need an API key to try it? No. The test suite and `harnessie eval` run against a mock brain offline. You only need a key (or a local endpoint) to run a real workflow.

Can I run it fully offline on open-source models? Yes. Point the task classes you use at the `local` tier in `config/models.yaml` and use any OpenAI-compatible server (Ollama, vLLM, llama.cpp). Leave the key env unset.

Does it run on Linux? Yes, with a sandbox backend present (bubblewrap preferred, then firejail, then docker for the base workspace sandbox). A nonempty ownership overlay currently requires bubblewrap or firejail to pass its nested read-only probe; Docker refuses that profile. Without a usable backend or required profile, shell-using workflows fail closed by design. Windows should use WSL2, which presents as Linux.

What happens if a worker goes off the rails? The gate is the backstop: deterministic checks plus an independent verifier that fails closed, then an automatic reformulate-effort-tier ladder, then a human halt. Ownership lanes and the sandbox bound what a single worker can touch in the meantime.

Where is my run's data? Under `runs/<run_id>/`: `journal.jsonl` (the resume ledger), `events.jsonl` (the hash-chained audit log), `proofs/` (check outputs), and `decisions/` (contested-phase records). This directory is gitignored.

How do I make an agent stop overwriting another agent's files? Declare lanes in `OWNERSHIP.yaml`, or rely on first-writer-owns. Cross-agent writes are refused with a `request_change` remedy, and interpreter or test-runner attempts see the denied paths as read-only.

## See also

- [Getting started](getting-started.md): from install to a first real run.
- [ARCHITECTURE.md](../ARCHITECTURE.md): the design rationale and source-to-decision map.
- [GOVERNANCE.md](../GOVERNANCE.md): consent, ownership, contests, and audit in full.
- [SECURITY.md](../SECURITY.md): the threat model and sandbox backends.
- [ROADMAP.md](../ROADMAP.md): what is next and platform support.
