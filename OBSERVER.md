# Offline observer

Introduced in Harnessie 1.3.0 source; published packages start at the corrective 1.3.1 release. AIDR-0009 authorizes the deterministic offline slice only. Check the installed version before use; the 1.2.0 package does not contain this command.

The observer reads one existing run journal and writes derived JSON and Markdown. It does not construct models, load plugins, start a runner, append events, alter routing, or grant approval. Exit 0 means observation succeeded, not that the run passed. A halted run can be observed successfully.

## Use

Replace: PROJECT_PATH -> absolute path to the Harnessie project containing runs/
Replace: RUN_ID -> existing single run-directory name
Customize
```bash
harnessie --root "PROJECT_PATH" observe RUN_ID
```

Output is `runs/RUN_ID/observer/narrative.json` and `narrative.md`. Errors go to stderr with exit 2 and a stable diagnostic code. No traceback or source payload is printed. The command has no follow mode or commentary option. Automatic observation is a separate opt-in on `run` and `resume`, described next.

Run identifiers begin with an ASCII letter or digit and contain only ASCII letters, digits, dot, underscore and hyphen, up to 128 characters. Paths through symlinks and nonregular or multiply linked input/output files refuse. POSIX directory descriptors and no-follow opens are required; unsupported platforms fail closed.

## Automatic observation on run and resume

Unreleased source after 1.6.0; the published 1.6.0 package does not have this option. `harnessie run` and `harnessie resume` accept `--observe`. It is off by default, and without it a run creates no observer directory.

Replace: PROJECT_PATH -> absolute path to the Harnessie project
Replace: WORKFLOW_PATH -> workflow file, relative to the project
Replace: GOAL_TEXT -> the goal for this run
Customize
```bash
harnessie --root "PROJECT_PATH" run "WORKFLOW_PATH" --goal "GOAL_TEXT" --observe
```

With the option, the runner observes its own journal once the workflow call returns. That covers completion and every halt the workflow call returns: `needs_human`, `needs_arbitration`, `needs_approval`, and a refusal inside that call before its first phase. A refusal before the workflow call starts is not observed; see Limits. It runs the same code as `harnessie observe RUN_ID` and loads no workflow file, so the same journal bytes give byte-identical files from either path.

Automatic observation is model-free and changes nothing else about the run:

- It appends no event. The journal of an observed run has the same event kinds in the same order as an unobserved one, and the narrative's `source_sha256` is the journal as the run left it.
- Phase outcomes, the run summary and the process exit status are the same with and without the option.
- The narrative is written outside the workspace, and the harness never places it in an agent, verifier or tool context, in project memory, or in approval or routing input. The memory digest that reports earlier runs reads their step journals only. The runner also hides `runs/` from the `run_shell` commands and gate checks it launches, within the limits [SECURITY.md](SECURITY.md) states.
- A later attempt with the option replaces the narrative. A later attempt without it leaves the earlier files in place. They then describe an older journal, which their `source_sha256` shows.

On success the command prints `observer: wrote runs/RUN_ID/observer/narrative.md` after the run summary. If observation fails it prints `observer failed: CODE; the run result is unchanged` to stderr and the exit status is still the run's. `CODE` is a diagnostic from the table below, or `observer_error` for any other failure. No exception text is printed. A failed observation follows the rules below for what it leaves on disk.

Limits:

- Hiding `runs/` from child commands has native evidence on macOS Seatbelt only. Bubblewrap and firejail must prove it on the real directory at run time or the command is blocked, and docker hides it by never mounting it; none of the three ran on a test host for this change. It covers commands the workflow runner launches. In-process plugins are operator-trusted code and can read any file the process can.
- Refusals before the workflow call starts are not observed: the cost-preview refusal of a live run with no budget ceiling, a plugin admission refusal, and a resume refused because the journal's accounting or hash chain cannot be replayed. Run `harnessie observe RUN_ID` for an integrity diagnostic.
- The option applies to one invocation. A resume does not inherit it from the original run.
- An exception or interrupt that ends the process leaves no automatic narrative. Run `harnessie observe RUN_ID` afterwards.
- An attempt refused inside the workflow call before any phase (invalid workflow, maiden-voyage or blast-radius configuration, an inward-manifest refusal, a secret in the goal, a resume refused for contract drift) is reported as `needs_human` with an `attempt_refused` finding that names the event kind. The reason, path and detail stay in the journal. The run summary and exit status remain the authority for what happened.
- Python callers pass `observe=True` to `WorkflowRunner` and read `runner.observation`, which is `None` when the option is off. It is a status record for the caller, not an event and not run input.

## Input and integrity

The CLI reads a snapshot of `events.jsonl`, limited to 64 MiB, and verifies its sequence numbers and previous-line hashes using the audit module's snapshot verifier. The journal must contain at least one nonblank record and end with a newline. Complete malformed lines, duplicate JSON object keys, nonfinite JSON numbers and malformed interpreted events refuse. No source repair or event append occurs.

The derived output identifies its source SHA-256. A journal that changes during the read/check window refuses with `source_changed`; retry after the run stops. This is offline observation, not a lock on a running writer. Hash-chain validity establishes consistency of the supplied snapshot, not authenticity: a full rewrite, or an unanchored terminal event change, cannot be excluded by the journal alone.

| Diagnostic | Meaning |
|---|---|
| `unsafe_path` | Invalid identifier, unsafe file type/link, inaccessible boundary, or unsupported no-follow operations |
| `missing_input` | Missing, empty or whitespace-only journal |
| `malformed_json` | Invalid UTF-8/JSON, nonfinite JSON constant or excessive parser nesting |
| `partial_record` | Journal does not end with a complete newline-terminated record |
| `chain_break` | Sequence or previous-line link verification fails |
| `invalid_event` | Interpreted event metadata has missing or invalid fields |
| `input_too_large` | Journal exceeds the read limit |
| `source_changed` | Snapshot changed while being observed |

Path checks precede reading; decoding and chain checks precede interpretation. When safe, input failures replace old narratives with a minimal integrity diagnostic, empty phases, and `outcome: integrity_error`. Unsafe paths and changing inputs can leave prior outputs in place; those files are not a successful result of the failed invocation. Check the command exit status and source digest. Files are replaced individually using staged writes. An interrupted publication can leave different generations of JSON and Markdown; compare their source digests and rerun before consuming them together.

## Interpretation and citations

The JSON envelope has `schema_version: 1`, `run_id`, `source_sha256`, `chain`, `outcome`, ordered `phases` and ordered `observations`. Successful outputs include `outcome_seq`. Phase objects contain `name`, source `seq`, `origin`, `execution`, `validation` and their findings. Every finding cites existing sequence numbers. Pre-parse integrity diagnostics can have no sequence citation because no valid event is available.

Required common fields are a nonempty `kind` and a sequential integer `seq`. Unknown event kinds remain uninterpreted. They do not create completion or authority. Optional fields listed below are checked when consumed; raw goals, content, reasons, model prose, bid rationale and unknown payloads are omitted.

| Interpreted event | Required or consumed fields | Meaning |
|---|---|---|
| `workflow_start` | Optional string `run_id` | Starts or resumes a run attempt; clears earlier completion evidence |
| `workflow_done` | Optional map of string `statuses` | Ends an attempt; explicit halt statuses remain halts, not success |
| `workflow_config_invalid`, `maiden_config_invalid`, `blast_radius_config_invalid`, `inward_manifest_refused`, `resume_refused` | Optional string `phase` on `resume_refused` | The attempt was refused before any phase; outcome `needs_human` until a later `workflow_start` |
| `secret_egress_halt` | String `phase`; interpreted only when it is `(goal)` | A secret in the goal refused the attempt before `workflow_start`. The same kind inside a phase is not interpreted here; that phase's own status reports the halt |
| `phase_start` | Nonempty string `phase` | Marks a phase active; resets its current route and validation attempts |
| `phase_done` | Nonempty strings `phase`, `status` | Records status and ends that phase's active interval |
| `routing_trace` | Nonempty strings `agent`, `tier` | Records the phase's latest evidenced tier and route history |
| `model_turn` | Optional nonnegative integer `tokens` | Sums only explicitly reported token counts, with supporting sequences |
| `check` | Nonempty string `name`, boolean `passed`; optional positive integer `attempt` | Records deterministic check metadata |
| `gate_verdict` | Boolean `passed`; optional positive integer `attempt` | Records gate outcome without copying model reasons |
| `ownership_claimed` | Nonempty strings `agent`, `path` | Records a claim, not proof the file was written |
| `position_recorded` | Nonempty strings `phase`, `label`, `stance`; optional string `provider`, `summary` | Supports only the explicitly defined predicates below |
| Synthetic `bid_recorded` | Nonempty strings `phase`, `tier` | Retains supplied origin metadata only; no bidding implementation |
| Synthetic `bid_outcome` | Nonempty strings `phase`, `tier`; optional list `premortem_scores` | Notes supplied scoring evidence without endorsing it |

An explicit event phase wins. Otherwise, interpretation attaches only when exactly one phase is active. Untargeted events during overlapping phases remain unattributed and produce an informational finding. Route information from one phase is never used to fill another phase's missing route. Execution totals cover observed events across activations; validation attempts describe the latest activation. Missing counters are not proof of zero cost.

`completed` means a completion event is present with no active or unresolved phase status. `needs_human`, `needs_arbitration`, `needs_approval`, `failed` and `cancelled` remain distinct observed outcomes. A refusal event with no later `workflow_start` makes the outcome `needs_human` and cites the refusal in `outcome_seq`, whatever an earlier attempt left: a completed run whose resume was refused reads `needs_human`. Missing completion or unfamiliar status semantics remain `in_progress`. This is not independent verification of a passing run.

## Versioned finding predicates

| ID | Predicate and limit |
|---|---|
| `escalation_without_lower_rung_failure` | Same phase and agent climb within local/cheap/mid/frontier without an intervening failed check or gate verdict. Other tier names and effort-only changes are not ranked. This observes missing lower-rung failure evidence, not a policy violation. |
| `scope_drift` | An ownership claim is outside explicitly supplied exact-file or trailing-slash directory declarations. The pure Python API accepts a workflow snapshot for this comparison; the CLI does not load mutable workflow files. |
| `unparseable_output` | A recorded position summary begins with the runtime's unparseable-stance marker. Abstention alone does not establish parsing failure. |
| `provider_monoculture` | At least two positions explicitly report the same provider. Missing providers are not inferred from model names. |
| `premortem_scored` | A supplied synthetic bid-outcome event contains a nonempty scoring list. No scoring or calibration is performed. |
| `ambiguous_phase` | An interpreted event lacks a phase while multiple phases are active. No per-phase attribution is invented. |
| `attempt_refused` | One of the refusal events above is present. The finding cites it and names its kind only. It stays in the findings after a later attempt succeeds, as history. It does not say why the attempt was refused or whether the refusal was correct. |

Findings are sorted by first cited sequence, phase and ID. Structured labels can still contain sensitive metadata, so output stays local. Markdown escapes dynamic values; citation presence is not an injection defense or proof of reviewer independence.

## Verification and upcoming work

Pytest covers deterministic replay across processes, source immutability, stale-output diagnostics, path boundaries, no runner/model construction, malformed metadata, incomplete/halted runs, parallel ambiguity and payload omission. The active `evals/observer.yaml` suite exercises eleven deterministic scenarios; an unknown expectation fails rather than being ignored.

`tests/test_runner_observation.py` covers the automatic option: default off, journal neutrality, byte equality with the command, eight halt shapes and a refused resume, contained observer failure with an unchanged journal and exit status, and a unique sentinel that the harness never places in a model call across a resume that injects earlier-run state. `test_shell_cannot_pull_the_narrative_into_context_under_the_real_sandbox` runs without a sandbox stand-in: after an observed halt, the resumed worker's interpreter read of the narrative and journal is denied and the verifier's parent-directory search is refused. The halt shapes are a rejected gate, a failed check, dissent awaiting arbitration, a maiden voyage awaiting approval, an invalid workflow, an invalid maiden-voyage type, an inward-manifest refusal and a secret in the goal. Invalid blast-radius configuration has no case of its own; it is covered by the structural test that observation follows every return of the workflow call.

Bid modes, model commentary, related role/schema changes, live-provider calibration and follow mode are not implemented. They are separately gated slices in the active capability program. The operating ladder's live Narrate experience is not completed by `harnessie observe` today.
