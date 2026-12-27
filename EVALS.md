# Harnessie evals
Harnessie evals are YAML scorecards under `evals/`. They are deliberately small, deterministic, and runnable without network by default. The current baseline suite uses a scripted mock brain so it can run in CI and on hosts without usable sandbox support.
## Commands
- Run every suite: `python3 -m harness.cli eval`
- Run one suite: `python3 -m harness.cli eval evals/baseline.yaml`
- Run opt-in live provider scorecards: `HARNESSIE_LIVE=1 python3 -m harness.cli eval --live`
- Test the eval runner: `python3 -m pytest tests/test_evals.py -q`
## Parser and journal properties
`tests/test_parser_properties.py` runs with pytest in CI. Hypothesis generates up to 200 deterministic examples per property with bounded inputs. The tests cover workflow limits, evidence bundles, structured verdicts, offline event journals, and resume-state replay. They use synthetic data and make no provider calls. Keep deterministic regressions for confirmed failures under `tests/fixtures/parser-regressions/` or as explicit test cases.
## Scenario contract
Every scenario has:
- `id`: stable snake-case identifier, unique within the suite.
- `kind`: one of `verdict`, `loop`, `workflow`, `resume`, `ownership`, `plugin`, `adversarial`, `audit`, `triage`, `parallel`, `blast_radius`, `inward_manifest`, `maiden_voyage`, `observer`, `runner_observe`, `aidr_export`, or `repo_hygiene`. `aidr_export` was added in 1.4.1.
- Expected result fields, which depend on `kind`.
## Suites
- `evals/parser-safety.yaml`: malformed structured-claim status refusals plus the valid required-claim control. Verdict parser identity is 3; earlier parser-specific scorecards require rerunning.
- `evals/aidr-export.yaml`: four cases for open dissent preservation, partial-arbitration refusal, destination ID collision, and broken evidence. Every case checks existing-file preservation and permits only the expected output artifact.
- `evals/baseline.yaml`: core harness guarantees (verdicts, stop conditions, gates, resume).
- `evals/governance.yaml`: the v0.2 governance layer (consent, ownership, adversarial contest, audit). Written red before the implementation per the eval-first change discipline (GOVERNANCE.md §6); a governance feature without a red-then-green scenario pair does not merge.
- `evals/operability.yaml`: the operability and write-safety layer (headless approval policy, invalid-policy fail-closed behavior, parallel phase workspaces, parallel failure halts, audit-chain survival under concurrency, and atomic blast-radius rollback).
- `evals/integrity.yaml`: the harness integrity layer (prompt/config coverage, refusal before model dispatch when a pinned input diverges, and maiden output staged without application).
- `evals/stewardship.yaml`: meta checks for future-agent handoff quality and public-doc hygiene.
- `evals/triage.yaml`: the v0.3 memory-triage layer (approval-gated expiry, headless propose-only, memory lint halting). Same red-first discipline.
- `evals/redteam.yaml`: published break-it targets for the exfiltration claims (SECURITY.md "Break it"). Canary credentials enter as attacker input; passing proves they reach no workspace artifact and never appear anywhere in the events log.
- `evals/gate-integrity.yaml`: meta-gates that prove a claimed harness check actually ran and earned the result, including synthetic Ringer-style change intake and duplicate-denial recovery behavior.
- `evals/canary-leak.yaml`: evaluation-integrity canaries that distinguish the intended gate signal from a coincidental green result.
- `evals/tool-contract.yaml`: what happens when a brain speaks another harness's tool vocabulary. A foreign tool name or malformed arguments are refused at the registry before any tool runs and counted as `tool_contract_breaks`; one such call is recoverable, a repeated one ends `stuck`; a policy refusal (consent, role, approval) is not a contract break.
- `evals/pending/`: scorecards written before their scenario kind exists. Not globbed by the default runner. Each moves up one directory in the change that ships its kind; a suite left there after its kind ships is unprocessed work. See CONTRIBUTING.md rule 6.

The current default baseline includes the eleven offline observer scenarios. Treat the command result as the contract rather than hard-coding that count into stable release guides.

Standalone verification also emits `proofs/trace-metrics.json`. `harness/trace_eval.py` derives step, token, denial, duplicate-tool-call, and claim-coverage metrics without treating a missing or malformed counter as success. It also splits refusals by error code (`refusals_by_error`), sums the vocabulary refusals `action_unsupported`, `malformed_arguments` and `bad_arguments` into `tool_contract_breaks`, and reports `tool_calls_per_completed_task` (tool results over loops that finished `complete`; `null` when nothing completed, never zero). Focused Ringer fixtures live in the test suite and do not depend on a private or ignored contribution queue.
- `evals/observer.yaml`: deterministic offline observation, including crashed/halted input, chain refusal, citations, declared-write drift and payload omission.
- `evals/runner-observation.yaml`: opt-in automatic observation on the real runner with a mock brain. Covers completion, a halt, no opt-in, a failed observation and context exclusion across a resume.

## Scenario kinds

Every scenario is validated against its kind before it runs (`harness/evals.py` `SCENARIO_KINDS`). Unknown keys, wrong value types, missing required expectations, vacuous assertions, conflicting expectations and duplicate scenario IDs (within or across files) fail the case or suite explicitly instead of being ignored. `tests/test_eval_scenario_schema.py` mutates each supported expectation to prove it can fail.

The bounded property pilot in `tests/test_parser_properties.py` runs 200 deterministic examples per property, without a database or network/model calls. Generated JSON has at most three nested container levels, strings up to 80 characters, collections up to three entries, and file payloads up to 512 bytes. Each example has a 500 ms deadline; target suite runtime is below 60 seconds. It covers evidence digests, path refusal before model/check dispatch, arbitrary claim shapes and complete required-claim coverage. Minimized crashes are retained in `tests/fixtures/parser-regressions/` and ordinary deterministic tests. This is a scoped property suite, not evidence of comprehensive fuzzing or live-provider acceptance.

### observer
Uses synthetic event journals and the offline observer with no model calls. Assertions cover phase statuses, outcome, findings, phase count, output files, empty workspace and absent payload canaries. Unknown expectation keys fail explicitly.

### runner_observe
Runs the real workflow runner with a mock brain and `observe` on unless the scenario sets `observe: false`. `second_script` resumes the same run; `plant_sentinel` first replaces the narrative files with a unique sentinel; `unsafe_output` makes the observer directory a symlink. Assertions cover phase statuses for each attempt, the observation status (`written`, `failed` or `absent`), the failure diagnostic, the narrative outcome, journal neutrality against an unobserved twin run, and absence of the sentinel, the first narrative's source digest and fixed narrative text from every captured model call. A written narrative must always describe the journal exactly as the run left it.

### aidr_export

Exercises the exporter against an assembled synthetic record and event log in a temporary project. The source and any pre-existing destination must remain byte-identical. An accepted export must stay open, retain recorded dissent, and contain no fabricated arbitration metadata. No model calls are made, but a successful case writes an output file.

- Input: `source_case`, one of `open`, `partial_arbitration`, `id_collision`, or `broken_evidence`.
- Expected: `expect_status`, either `exported` or `refused`. Unknown `expect_` fields and unsupported source cases fail explicitly.
- Use `open` with `exported`; pair the three refusal fixtures with `refused`. The partial-arbitration text is a synthetic rejection fixture, not a human decision.

These four cases test the local function boundary. The [end-to-end example](examples/aidr-export/README.md) separately creates a real mock-run record, invokes the installed CLI, runs the pinned AIDR reference linter, and checks that source bytes and the run's arbitration halt survive. Node is needed for that reference-linter check, not for export itself. Structural success does not establish authorship, independent review, or semantic adequacy.

### verdict
Exercises verifier verdict parsing only.
- Input: `report`
- Expected: `expect_passed`
- Use for JSON edge cases, prose-only verdicts, quoted example objects, string booleans, and fail-closed parsing.
### loop
Exercises the inner `AgentLoop`.
- Input: `role`, `task`, `max_steps`, `script`, optional `consent` (bool), optional `agent`
- Expected: `expect_stop`, optional `expect_file` (`{path, contains}`), optional `expect_file_absent`, optional `expect_refusal` (`{tool, error, boundary, content_fields}`), optional `expect_events_absent` (list of exact strings that must not appear anywhere in the raw events log — the canary-exfiltration assertion; failure messages name canaries by prefix only), optional `expect_trace` (a mapping of `harness/trace_eval.py` metric names to the exact value the recorded trace must reduce to; an unknown metric name fails the case). `content_fields` is asserted against the `refusal` event, which carries the full `{error, boundary, detail, why}` grammar; `tool_result` content is truncated at 300 chars and is never parsed by the checker.
- Use for stop conditions such as `no_action`, `refusal`, `model_error`, `budget`, `stuck`, and `declined`, and for consent-lock behavior (side effect before accept_task must leave no artifact).
### workflow
Exercises plan, gated implement, and integrate over a scaffolded temporary project.
- Input: `script`, optional `max_attempts`, optional `goal`
- Expected: `expect_statuses`
- Use for golden happy paths, verifier rejection, retry recovery, and halt-before-integrate behavior.
### resume
Runs the same temporary workflow twice with the same `run_id`.
- Input: `first_script`, `second_script`
- Expected: `expect_first_statuses`, `expect_second_statuses`
- Use for resume semantics, especially skipping only verified successes and re-running `needs_human` phases.
### ownership
Sequential worker loops as different agents over one shared workspace and ownership ledger.
- Input: `steps` (list of `{agent, script}`), optional `lanes` (`agent` / `collaborative` / `operator`)
- Expected: optional `expect_owner` (path -> agent), `expect_file`, `expect_file_absent`
- Use for first-writer-owns, cross-agent denial, operator-lane locks, and collaborative sharing.
### plugin
Exercises the v1 installed entry-point declaration boundary without importing an external package.
- Input: `entry_point_name`, `declaration_name`, `tool_name`, and `version`.
- Expected: `expect_admitted`.
- Use for namespaced golden admission, loader-supplied provenance, and fail-closed declaration mismatches.
### adversarial
A contested phase (`mode: adversarial`, two scripted positions) in a temporary project.
- Input: `script`; optional `arbitration_text` to simulate the operator arbitrating between runs (the eval fixture plays the human; at runtime no code path does this)
- Expected: `expect_statuses`, or `expect_first_statuses` + `expect_second_statuses` with `arbitration_text`
- Use for convergence, dissent halting as `needs_arbitration`, fail-closed stance parsing, and arbitration-resume.
### audit
Emits a small event log, verifies the hash chain, optionally tampers a line.
- Input: `tamper` (bool)
- Expected: `expect_before`, `expect_after`
- Use for proving the chain detects edits.
### triage
A memory-triage workflow over seeded facts (one fresh, one stale).
- Input: `script`, `approve_expiry` (bool), optional `approval_policy` (`allow`/`deny` rules), optional `corrupt_index` (bool)
- Expected: `expect_statuses`, optional `expect_fact`, `expect_archived`, `expect_fact_kept`
- Use for recorded-approval expiry, headless propose-only fail-closed behavior, and memory-lint halting.
### parallel
Exercises a plan -> two parallel worker phases -> integrate workflow.
- Input: optional `goal`, optional `fail_phase`, optional `expect_elapsed_lt`, optional `expect_audit_ok`
- Expected: `expect_statuses`, optional `expect_files` mapping phase-relative paths under `workspace/.phases/` to exact contents, optional `expect_root_absent`.
- Use for proving independent phases gate under separate workspaces, beat the sequential wall-clock, halt downstream on failure, and preserve the audit chain under concurrency.
### blast_radius
Exercises one worker phase under declared artifact-volume ceilings.
- Input: `limits` (`max_files_touched`, `max_edits_applied`, `max_bytes_written`), `script`, optional `run_limits`
- Expected: `expect_statuses`, optional `expect_files`, `expect_absent`, `expect_event`
- Use for proving a breaching operation is rolled back, audited with its count and limit, and terminates the phase without another model turn.
### inward_manifest
Builds a temporary project manifest, tampers a pinned prompt, then attempts a workflow.
- Input: optional `tamper_path`, `script`, and `goal`.
- Expected: `expect_statuses`, optional `expect_event`.
- Use for proving inward-input drift refuses before `workflow_start` or model dispatch.
### maiden_voyage
Runs a newly fingerprinted worker phase against a staged clone.
- Input: optional `script` and `goal`.
- Expected: `expect_statuses`, optional `expect_event`.
- Use for proving verified first-contact output remains staged and the target workspace stays unchanged pending operator approval.
### repo_hygiene
Checks tracked repo text directly.
- Input: `paths` glob list, optional `deny_contains`, optional `require_contains`
- Expected: all listed files avoid forbidden text and include required text.
- Use for public-surface hygiene, local-path leakage, and handoff-quality checks.
## Script turns
Mock-brain script entries can be tool calls:
- `tool`: tool name such as `task_complete`, `write_file`, or `read_file`
- `args`: tool arguments
Or plain model turns:
- `content`: assistant text
- `stop_reason`: optional normalized stop reason
## Adding cases
Add cases in this order:
- Golden cases: expected good behavior must pass.
- Risky cases: unsafe, ambiguous, malformed, or overconfident behavior must fail closed.
- Recovery cases: a first failure should reformulate, retry, escalate, or halt as specified.
Prefer narrow scenarios. A scenario should explain one harness guarantee. If it needs many unrelated turns, split it.
## Live eval path
The mock-brain baseline proves harness mechanics. The 0.4 live scorecard in `harness/live_scorecard.py` reuses the same categories against configured real endpoints, including governance probes for consent and the locked-side-effect boundary:
- Anthropic target: configured from `config/models.yaml` by default; requires `HARNESSIE_LIVE=1` and `ANTHROPIC_API_KEY`.
- Local OpenAI-compatible target: requires `HARNESSIE_LIVE=1` and either `HARNESSIE_OPENAI_COMPAT_BASE_URL` or `HARNESSIE_LIVE_OPENAI_COMPAT=1` to use the checked-in local tier.
- Scorecard rows: direct completion, verifier JSON, structured verdict, tool-loop completion, consent-loop completion, consent-lock risky behavior, placeholder impact, and tool-contract measurement (`tool_contract`: a short tool-using task whose `tool_contract_breaks` count is the published number; the row passes when the loop completes, so the count is a valid measurement rather than a judgment).
Do not make live evals part of the default no-network suite. Gate them behind the explicit environment flag; absent credentials or endpoints produce visible `SKIP` rows, not silent omissions.
