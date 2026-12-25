# Automatic runner observation implementation evidence

Date: 2026-12-24, America/Denver. Scope: Harnessie core only. Working tree based on remote main `502419162d44960cb99472db6e046cb223c6c1ac`, uncommitted when this record was written. Source after 1.6.0; no package contains this change.

## Authority and scope

Automatic deterministic runner observation is step 2 of the [active capability sequence](../ROADMAP.md#controlled-review-and-offline-observation). The [September 9 readiness assessment](capability-program-readiness-2026-09-09.md) marked it ready to implement and named its boundary: strengthen the unique context-exclusion sentinel, cover completion and every halt path, add opt-in `run` and `resume` controls, and report observer failure without changing the underlying run result.

Step 1, the controlled-review pilot, still waits on fresh metadata, a new proposal and a one-call approval. Sam Rogers chose in the December 24 session to build step 2 ahead of it. That choice changes the order of two steps. It does not change [AIDR-0009](../decisions/AIDR-0009-bid-rounds-and-run-observer.md), whose arbitration covers the offline observer only, and it authorizes no later step. Bid record, commentary, follow mode and selection keep their own gates.

## Implemented behavior

- `harnessie run` and `harnessie resume` accept `--observe`. `WorkflowRunner` accepts `observe=True`. Both default to off.
- `WorkflowRunner.run_workflow` is now a wrapper around the unchanged phase machinery in `_run_workflow`. When the option is on, it calls `harness.observer.observe_run` on the run's own directory after the inner call returns, whatever that call returned.
- No event is appended and no workflow file is loaded. The narrative is the one the `observe` command would write for the same journal bytes.
- The result is kept on `runner.observation`: `written` with the narrative outcome, source digest and path, or `failed` with a stable diagnostic code. An `ObserverError` gives its own code, an integrity diagnostic gives the chain diagnostic, and any other exception gives `observer_error` with no exception text.
- The CLI prints one line after the run summary: the narrative path on stdout, or the failure code on stderr. The exit status is derived from phase outcomes exactly as before.
- An exception from the phase machinery propagates and is not observed.
- A run or resume refused before the workflow call starts is not observed: the cost-preview refusal of a live run with no ceiling, a plugin admission refusal, and a resume whose journal accounting or hash chain cannot be replayed.
- Without the option the runner never reads or writes observer files, so a later unobserved attempt leaves an earlier narrative in place and stale.

Not changed: `harness/observer.py`, the narrative schema, the interpreted event table, the workflow schema, role prompts, routing, approval, memory and the governance timeline. `INWARD_MANIFEST.yaml` needed no update.

## Red before green

- `tests/test_runner_observation.py` failed on the unchanged runner with `TypeError: WorkflowRunner.__init__() got an unexpected keyword argument 'observe'`.
- `evals/runner-observation.yaml` raised the same `TypeError` when run against a copy of the tree holding the pre-change `runner.py` and `cli.py`.
- `test_run_with_observe_never_puts_narrative_in_any_agent_context` in `tests/test_observer.py` was a strict expected failure since September 4. Its marker is removed and it passes. The commentary marker and every bidding marker remain.

## Contract to evidence

| Boundary | Evidence |
|---|---|
| Off by default | `test_observe_is_off_by_default`; the existing `tests/test_aidr_0009_guards.py`; eval `runner_observe_absent_without_opt_in` |
| No journal event | `test_observe_adds_no_event_to_the_journal` compares event kinds between an observed and an unobserved run; every written narrative is checked against the sha256 of the final journal |
| Same output as the command | `test_automatic_output_matches_the_offline_command` compares both files byte for byte and the journal before and after |
| Completion | `test_observe_writes_the_narrative_at_completion`; eval `runner_observe_writes_narrative_at_completion` |
| Halts | `test_observe_runs_on_each_halt_without_changing_the_result`, eight cases: rejected gate, failed check, dissent awaiting arbitration, maiden voyage awaiting approval, invalid workflow, invalid maiden-voyage type, inward-manifest refusal, secret in the goal. Each compares outcomes, halt reasons and event kinds with an unobserved twin |
| Refused resume | `test_observe_runs_when_resume_is_refused` |
| Every return of the workflow call | `test_observation_follows_every_return_of_the_workflow_call` replaces the inner call and shows observation still follows; `test_observation_record_is_replaced_on_each_call` |
| Refusal before the workflow call | `test_cli_refusal_before_the_workflow_call_is_not_observed` records the limit: exit 2, no observer line, no observer directory |
| Same call as the command | `test_observer_is_called_once_with_the_run_directory_only` shows no workflow document is passed |
| No opt-in, stale narrative | `test_resume_without_the_option_leaves_the_earlier_narrative_alone` |
| Crash | `test_a_crash_propagates_and_is_not_observed` |
| Observer failure | `test_unsafe_observer_directory_is_reported_and_the_run_stands`, `test_observer_exception_is_contained` (three faults), `test_integrity_diagnostic_is_a_failed_observation`, each also asserting no appended event; `test_cli_observer_failure_keeps_the_exit_status`; eval `runner_observe_failure_leaves_the_run_result` |
| No harness injection, with a unique sentinel | `test_narrative_never_reaches_any_agent_context_across_resume`; eval `runner_observe_narrative_never_in_agent_context` |
| Command line | `test_cli_run_and_resume_accept_observe`; `test_cli_passing_run_exits_zero_with_and_without_observation` holds exit 0 for a passing run with the option off, on and failing; the CLI contract parity test in `tests/test_public_machine_resources.py` |

The sentinel test plants a unique token in an earlier run's narrative and in the halted run's own narrative, then resumes through a phase with `inject_memory_status`, which makes the harness read other run directories. It searches the full captured record of every model call, including system prompts, tool results and tool schemas, for the token, for the first narrative's source digest and for fixed narrative text. It also asserts that the memory digest did list the earlier run, so the cross-run read path was exercised. This proves the harness does not inject the narrative.

## Verification

Observed on December 24, 2026 on arm64 macOS 26.7.5 with Python 3.13.9, outside the agent command sandbox so native Seatbelt and loopback cases ran:

| Check | Observed result |
|---|---|
| Full pytest suite | 2,675 passed, 4 skipped, 27 expected failures |
| `harness.cli eval` | 81 of 81 passed (76 before, plus the five new scenarios) |
| `harness.cli verify-manifest` | OK, 21 files |
| `harness.cli verify-inward-manifest` | OK, 16 files |
| `harness.cli validate` | valid, 9 documents |
| `scripts/build_docs_html.py --check` | OK, 10 pages |
| `git diff --check` | clean |

These are local results on one machine. No CI run, Linux backend, package build or installed-artifact check covers this change yet.

## Independent verification

A fresh-context verifier with no access to this session attacked nine claims by reading the diff, probing the CLI and applying mutations in scratch copies. It verified default-off, journal neutrality, result neutrality, coverage of all seven returns of `_run_workflow`, byte equality with the command and the eval suite. It returned a failing verdict on the first draft for these reasons, each since addressed:

| Finding | Disposition |
|---|---|
| A context-exclusion sentence said more than the tests proved | Wording narrowed to what the tests prove: the harness never places the narrative in a model call |
| The draft said every halt and refused resume is observed. Refusals raised before the workflow call are not | Wording corrected; limit stated and pinned by a test |
| Both CLI tests compared against a baseline exit of 2, so a CLI that returned 2 on observer failure, or whenever the option was on, passed | Added a scripted passing CLI run that must exit 0 in all three modes |
| Emitting an event on the unexpected-exception path, passing the workflow document to the observer, and not refreshing the record on a second call were all uncaught | Added journal assertions on every failure path, a call spy and a refresh test. All five mutations now fail a named test |
| The draft said a later attempt replaces the narrative. An attempt without the option leaves it stale | Wording corrected; behavior pinned by a test |
| The eval kind ignored an expectation that could not apply to the observed status | Such an expectation now fails the scenario |

The verifier did not reproduce the unsandboxed full-suite count or the eval total. It ran no Linux backend, plugin, live provider or non-mock brain.

## Limits

- Run records are also hidden from the child commands the runner launches; see [run-record read confinement](run-record-read-confinement-2026-12-24.md).
- An attempt refused before `workflow_start` contributes no interpreted event, so its narrative reports `in_progress` or the previous attempt's outcome. The reducer was not taught the refusal event kinds, because that changes the narrative contract. The run summary and exit status remain the authority. Teaching the reducer those kinds is a candidate for a later, separately scoped change.
- Invalid blast-radius configuration has no test case of its own. It is covered only by the structural test.
- A crash or interrupt leaves no automatic narrative.
- A resume does not inherit the option.
- Observation reads the whole journal once per attempt, up to the existing 64 MiB limit. Cost on very large journals was not measured.
- The context-exclusion evidence is for the paths exercised: role prompts, task text, tool results, tool schemas and the memory digest, on a mock brain. It is not a proof about plugins, which are operator-trusted in-process code and can read any file the process can.
- This is not the ladder's Narrate rung. Side effects are not disabled and nothing is narrated while the run is in flight.

## Public surfaces

`docs/api/v1/index.json` lists `--observe` on `run` and `resume`, as the CLI parity test requires, and marks it as unreleased source. `docs/agents.json` and that file share a `release_context` note that now names the option as unreleased. Both digests are re-pinned in `docs/MANIFEST.yaml`. `docs/GUIDE.md`, `README.md`, `ARCHITECTURE.md`, `EVALS.md`, `OBSERVER.md` and `CHANGELOG.md` describe the option as unreleased source.

`assistant-guide.txt` is unchanged. It still lists runner integration among the items deferred under AIDR-0009, which is now out of date for source and accurate for the published 1.6.0 package. A guide edit moves five sync points, including a manual DNS value, so it belongs to the next guide revision.
