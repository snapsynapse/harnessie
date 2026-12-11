# PRD-001 | How do we know the AI fixed it?

Harnessie 2.0 • Draft 3 for Sam Rogers, Snap Synapse LLC • 2026-12-11 • Approval pending

## Direction and remaining decision

A maintainer receiving a patch should be able to answer three questions. Did the intended test run? Could it catch the reported defect? What still needs a person's judgment?

Sam confirmed the staged migration on December 11. Start with verify and compare. Prioritize clear migration guidance over maintaining old behavior. Strongly recommend stating the expected failure up front, while keeping the first comparison accessible without it. The assisted approach below is a proposal for review. The interoperability profile stays inside Harnessie. This draft authorizes no inference, publication, downstream change or release.

| Decision for review | Proposed default |
|---|---|
| What earns a successful fix comparison? | Accept a reviewed expectation supplied up front or confirmed from the baseline before the proposed result is visible. Allow an immediate comparison without either. Report its limits explicitly. |
| How far does 2.0 reach? | Change the verification family first. Inventory and document every CLI command before release. Keep unrelated commands on their documented contracts until separately migrated. |
| How do existing integrations migrate? | Publish the mapping and tested version pairs. Pin older integrations to compatible 1.x releases. No compatibility switch in 2.0. |
| What justifies an independent profile? | Actual external reuse, a second implementation outside our control, and a concrete maintenance problem that separation would solve. |

## Problem and product promise

A developer receiving work from multiple coding agents can already run tests. The expensive part is deciding whether a green run answers the question someone asked. A reviewer who spots a missing test today should be able to reuse it on the next change. A recipient without the development environment should understand the remaining uncertainty.

**Run a reviewed check on both versions, challenge what it proves, and keep a receipt another person can question.** The user's existing editor, agent and CI remain in place. Start locally without a model or account. Full orchestration is optional.

[proofcheck](https://github.com/bhaskargurram-ai/proofcheck) already compares PR tests and replays issue examples. [Ringer](https://github.com/NateBJones-Projects/ringer) runs baseline and worker checks. [DiffCI](https://github.com/DiffCI/core) records executed and skipped checks. The hypothesis to test is whether Harnessie helps reviewers catch misleading successes faster and carry that learning into later work. A trusted regression test in ordinary CI may already be sufficient.

## The first experience

Recommend “What would we have seen if the agent had done nothing?” Let someone start with an existing test and two prepared workspaces, without a criteria file, model or new configuration. Explain how to use temporary copies. Show the commands, scope and data destination before execution. A visitor with no prepared workspaces can use the recorded replay immediately.

In the [recorded Café exercise](examples/verify-first-trial/tutorial-run-2026-11-25.md), the original two passing tests missed an accented character. Invite the visitor to predict the outcome before revealing the third test.

| Reviewed example | Original | Proposed | Conclusion |
|---|---|---|---|
| Basic formatting | Pass | Pass | These examples still work. |
| Keep the e in Café | `caf-au-lait` | `cafe-au-lait` | The named defect was reproduced and the example now passes. |
| Other writing systems | No check supplied | No check supplied | The broader claim remains open. |

The last row is a human observation. A classifier may suggest a gap. Only an actual run supplies an executed result.

## R0. Make execution and evidence interoperable

### R0.1 Breaking change and command scope

**BREAKING in Harnessie 2.0. Exit 1 no longer means a confirmed rejection. Exit 2 no longer means cannot verify. Exit 3 means inconclusive.** These are proposed defaults for `verify` and `compare` in both human and machine modes. The local comparison prototype is unreleased. Existing 1.x installations retain their behavior.

Keep product major version, contract identity and result schema version separate. Reuse the experimental `posix-json-v1` pilot conventions. A product major release does not promote the pilot to a universal standard. Use a Harnessie-specific schema that embeds the common fields. Do not claim that another producer's strict schema accepts Harnessie records.

| 2.0 exit | Operational status | Gate status | Meaning and action |
|---|---|---|---|
| 0 | complete | accepted | The requested gate earned its stated result. Check its scope. |
| 0 | complete | not_requested | Help or explicitly diagnostic reporting only. Never use this as acceptance. |
| 1 | failed | not_evaluated | Unclassified operational failure. Inspect retained diagnostics. |
| 2 | complete | rejected | The requested policy was violated. Inspect the failing evidence. |
| 3 | complete | inconclusive | The run completed but evidence was insufficient. Obtain the missing evidence. |
| 64 | failed | not_evaluated | Invalid invocation or option combination |
| 65 | failed | not_evaluated | Invalid input data or unsupported input schema |
| 66 | failed | not_evaluated | Required input missing |
| 69 | failed | not_evaluated | Required capability or dependency unavailable, including an unavailable sandbox |
| 70 | failed | not_evaluated | Internal software error |
| 73 | failed | not_evaluated | Cannot create required output |
| 74 | failed | not_evaluated | Evidence read or write failure |
| 75 | failed | not_evaluated | Confirmed temporary failure |
| 76 | failed | not_evaluated | Invalid upstream protocol or inconsistent producer response |
| 77 | failed | not_evaluated | Permission or authorization denied |
| 78 | failed | not_evaluated | Invalid configuration |

The 64–78 subset follows [BSD sysexits conventions](https://man7.org/linux/man-pages/man3/sysexits.h.3head.html). Use the narrowest supported reason. Preserve termination by signal separately. Reserve 126, 127 and shell signal statuses. Never classify from the integer alone across tools.

### R0.2 Migration by meaning

| Source and observed meaning | Old exit | 2.0 exit |
|---|---|---|
| 1.x verify, valid scoped pass | 0 | 0 for the same gate and sufficient evidence |
| 1.x verify, refuted required claim or confirmed check failure | 1 | 2 |
| 1.x verify, child setup error previously flattened to failure | 1 | Specific operational code if established, otherwise 1 |
| 1.x verify, completed evaluation without sufficient evidence | 2 | 3 |
| 1.x verify, missing criteria, unavailable sandbox or invalid invocation | 2 | 66, 69 or 64 respectively |
| Local compare, failing command becomes passing | 0 | 0 only when R2 is met. Otherwise 3 or an evidenced operational failure. |
| Local compare, confirmed final regression | 1 | 2 |
| Local compare, both pass without reproducing a defect | 2 | 3 for the fix gate |
| Local compare, invalid paths or blocked launch | 2 | Applicable operational code |

A historical number alone cannot recover a lost cause. Preserve its source version and raw value. Mark unknown meaning explicitly. In 2.0, `legacy_exit_code` is informational and nullable. Populate it only where a released 1.x behavior is established for the same inputs. Compare has no released 1.x equivalent. Consumers must ignore this field for routing.

- AC0.1 Publish a command inventory covering defaults, help, parser errors, consumers and examples. Tag each as migrated, unchanged or new. Include run, resume, audit, eval, validate, manifest checks, ownership and exports. Snapshot unchanged commands against the last released 1.x behavior.
- AC0.2 Document a tested 1.x pin and rollback path for older consumers. Show how to migrate a shell check and a CI job. Reject unknown contract selectors before side effects. Maintain historical fixtures without shipping a second runtime behavior.
- AC0.3 Put the breaking-change notice and mapping in CLI help, README, migration guide, release notes, package documentation and the Action compatibility table. Include both a real rejection and a no-tests example. Label recorded 1.5.1 outputs by version.
- AC0.4 Test the existing Action's advisory branch, which can convert legacy 2 to job success. Prevent an old adapter from interpreting a 2.0 rejection as advisory. Pin compatible pairs or refuse unsupported combinations before execution. In 2.0 advisory mode only a validated inconclusive record may soften a job, with the original exit and verdict visible. Never soften rejection, operational failure or missing evidence. A shell consumer that checks only zero must invoke a gate command.

### R0.3 Terminal result and classifier extension

Human-readable output remains the display default. `--json` or explicit `--contract posix-json-v1` selects one terminal JSON object on stdout. Send diagnostics to stderr. Require a valid terminal object on every handled path, including help and parser errors after selection. Consumers reject missing, duplicate, malformed, stale or contradictory records even when the process exits zero. A killed process may leave no record. Never synthesize completion.

Proposed machine-readable example for an explicitly requested pytest gate under 2.0, with no collected tests. The legacy value models a launched nonzero child under 1.x.
```json
{
  "schema_version": 1,
  "contract": {"name": "posix-json-v1", "version": 1, "experimental": true},
  "producer": {"name": "harnessie", "version": "2.0.0", "command": "verify"},
  "terminal": true,
  "operational": {"status": "complete", "error": null},
  "gate": {"mode": "pytest", "status": "inconclusive"},
  "exit_code": 3,
  "legacy_exit_code": 1,
  "evidence": [
    {
      "check_id": "check-1",
      "tool": "pytest",
      "tool_version": "9.1.1",
      "native_exit_code": 5,
      "signal": null,
      "reason_code": "tests.no_tests_collected",
      "classification_source": "deterministic",
      "tests_executed": 0
    }
  ],
  "remediation": {"action": "inspect_test_discovery", "retryable": false, "safe_to_repeat": false}
}
```
- AC0.5 Ship versioned JSON Schema, valid and invalid examples, and cross-field validation. The actual process exit, terminal exit, operational status, gate and error must agree. A consumer checks the expected command, requested mode, input identity and fresh invocation as well as the schema. A successful help response cannot satisfy a gate.
- AC0.6 Preserve each native exit or null, signal or null, runner and adapter versions, launch state, check ID, phase, duration, outcome, truncation and private evidence references. Use null for unknown counts. Preserve original observations when later interpretations change. Do not infer a pytest invocation from arbitrary shell text.
- AC0.7 Operational errors carry a stable id, exit code, message, retryability and repeat safety. Include the applicable rule, responsible actor and next action in remediation. A temporary error does not authorize another attempt. Unknown side effects block automatic repetition.
- AC0.8 Keep deterministic observations, model suggestions, human confirmations and unknowns distinguishable. Use separate append-only interpretation records with source, evidence references, scope and timestamp. Never overwrite native evidence or let a model assign a process exit.

### R0.4 Pytest adapter

Map the [documented pytest exit codes](https://docs.pytest.org/en/stable/reference/exit-codes.html) for a trusted direct invocation. The table describes a required final check. Baseline interpretation follows R2. Record the actual version and validate fresh structured test results when the gate requires test identity.

| pytest | Meaning | Harnessie 2.0 default | Qualification |
|---|---|---|---|
| 0 | Runner succeeded | 0 | Require expected tests to have run and passed. Missing, skipped, deselected or only expected failures cannot satisfy required execution. Use 3 when evidence is insufficient. |
| 1 | Failures reported | 2 | Require evidence of a relevant test failure. Distinguish setup, teardown and fixture errors. Use an operational category for an established infrastructure cause and 3 for unresolved attribution after valid evaluation. |
| 2 | Interrupted execution | 1 | Preserve interruption or collection evidence. Do not infer user intent or retry. Use a narrower operational reason only with evidence. |
| 3 | Internal or plugin error | 70 | Preserve the runner failure, even if earlier tests passed. |
| 4 | Usage or configuration problem | 64 | Prefer 66, 69 or 78 for independently established missing input, dependency or configuration faults. |
| 5 | No tests collected | 3 | No behavior established. An explicitly requested nonempty discovery rule can separately reject with 2. |
| 6 | Warning limit exceeded | 2 | A warning policy failed. Do not report a failed assertion. [Added in pytest 9.1](https://docs.pytest.org/en/stable/how-to/capture-warnings.html). |
| Other | Unknown or customized status | 1 | Preserve the value and request an adapter. A contradictory promised report is a protocol error, 76. |

An explicitly selected generic exit-only check can establish only its documented process predicate. Keep it out of behavioral reproduction claims. For pytest, test both the installed 9.1.1 enum and a supported pre-9.1 version. A custom plugin redefining 5 as 0 cannot manufacture evidence that a required test ran.

## R1. Explain what passed

- AC1.1 The [standalone verifier](harness/verify_standalone.py) names the gate and its limits in the terminal and receipt. Checks-only success never implies that written claims were assessed. Show what would resolve an inconclusive outcome. No supplied checks in checks-only mode yields 3.
- AC1.2 Reach the [Café replay](docs/try.html) and [tutorial](docs/tutorial.md) from the homepage. Require keyboard operation, visible focus, narrow layout, a text alternative and no inference or account. Distinguish recorded results from live execution.
- AC1.3 Before a proposed check, explain which evidence is needed, which workspace it can change, where data would travel and what blocks it. Detect missing inputs, invalid policy and unavailable containment before spending model tokens.

## R2. Challenge the check

Use separate disposable workspaces, a fresh external report directory, the existing sandbox and network restrictions. Start with a reviewer-controlled pytest test. The same command can run different tests.

| Path | What the user supplies | What the result can establish |
|---|---|---|
| Start now | Existing command and workspaces | Show both outcomes. If a failure becomes a pass without a matched expectation, return 3 and explain how to strengthen the evidence. |
| Confirm the baseline | In an explicitly guided run, select a captured assertion and confirm that it is the intended bug before the proposed version runs | A matched result may satisfy the fix gate. No prose entry required. |
| Repeat in CI | A previously reviewed expected failure and test identity | Evaluate without prompts. Refuse missing or changed evidence. |

Example baseline prompt for the Café test

> The original returned `caf-au-lait`. The test expected `cafe-au-lait`. Is the missing e the bug you wanted to check?
>
> Confirm this example · Compare without confirming · Stop

The default selection never confirms. The receipt distinguishes an expectation specified in advance from one selected after observing the baseline. A guided selection can introduce bias. The pilot must test whether this shortcut changes acceptance errors.

- AC2.1 For a fix claim, bind the named test, reviewed definition, input, expected wrong observation and desired result before running the proposed version. A trusted adapter may extract a candidate from structured assertion evidence. Require explicit selection without a preselected answer. A reviewer can instead supply a predeclared expectation. Allow an expected missing API only when predeclared and matched. Never offer setup errors, empty discovery or arbitrary log text as confirming evidence.
- AC2.2 A complete fix gate accepts only when the expected defect appears before, the same test passes after, and all required final checks pass. A confirmed final regression rejects. Passing twice leaves the fix inconclusive. Missing evidence, unreviewed test drift or a different failure before leaves it inconclusive unless an operational error prevents evaluation.
- AC2.3 Define precedence in code. If the evidence channel, sandbox integrity or required receipt write fails, fail operationally and preserve partial observations privately. Otherwise a qualified final rejection outranks an inconclusive sibling. An independent required runner failure without a qualified rejection returns its operational code. Remaining missing evidence yields 3. For multiple operational errors choose the first in declared check order within the highest-priority category. Preserve every observed reason.
- AC2.4 Keep launched timeouts and resource violations blocking. Reject a demonstrated violation of a declared execution limit. A failed launcher or broken containment is operational. A timeout can never serve as the expected baseline assertion. Stop on terminal cleanup failures.
- AC2.5 A plain `compare` requests the fix gate. No comparison returns 0 just because both commands completed. An unconfirmed improvement reports “The command now passes. We could not establish what it fixed.” Show any final rejection or operational failure under AC2.3. Keep general no-gate reporting separate. Never modify source branches or silently create worktrees.
- AC2.6 Only explicitly guided interactive sessions may prompt. Headless runs never wait for input. Skipping confirmation preserves observations. A stop request cancels before the proposed run and cannot succeed. After viewing the proposed result, a user may save an expectation for a fresh run. Never upgrade the old receipt retroactively. Any change to the reviewed test, inputs or policy invalidates the saved binding.
- AC2.7 State the trust boundary. A patch can influence test discovery, plugins and reports. Record who controls the runner, test definitions and result channel. Require independently controlled evidence for a fix claim. When the adapter cannot distinguish a genuine run from a workspace-supplied report, limit the result to an observation and explain the missing assurance. Do not claim that a sandbox alone authenticates a test.

## R3. Give recipients a receipt they can challenge

- AC3.1 Derive Markdown and JSON from the same result. Show what ran, what changed, what remains open, and the next responsible actor. Map stable check IDs to private evidence. Label any withheld details. Keep author-provided labels visible as such.
- AC3.2 Record revision, dirty state, check and artifact digests, scope, runner and policy identity where observable. A digest checks consistency. It cannot establish authorship, execution or human approval. A changed test requires renewed review.
- AC3.3 Exclude commands, logs, machine paths and secrets from public summaries by default. Preview public labels. Export a separate replay package only by explicit choice. A second reviewer should reproduce the fixture from approved inputs without the original conversation.
- AC3.4 Preserve objections, proposed remedies and human decisions separately. Use an open AIDR for contested decisions where appropriate. A model cannot author arbitration. No exit code grants merge, deployment or publication authority.

## R4. Deterministic release checks and human evaluation

Run the following without a hosted model. Each blocking condition needs a failing fixture and a corrected counterpart. Assert actual subprocess status, stdout, stderr, validated terminal record, private evidence and public receipt together. Keep golden 1.x fixtures independent of the 2.0 implementation.

| ID | Scenario | Required observation |
|---|---|---|
| D01 | Frozen 1.x outputs, 2.0, old and new Action, strict and advisory jobs | No rejected or failed case turns green through remapping. Unsupported pairs stop. A pinned 1.x example still works. |
| D02 | All pytest exits, unknown exits, signal, missing executable, wrapper, plugin override, warnings plus failing tests | Preserve raw status and cause. A pytest 1 with warning overflow still reports the test failure. |
| D03 | Empty, duplicate, stale, truncated or malformed terminal records, JSON mixed with progress, wrong schema or mismatched exit | Consumer refuses acceptance. Producer death cannot be rescued by a previous artifact. |
| D04 | Café defect, unrelated missing dependency, changed assertion, all skipped, xfail, strict and non-strict xpass, deselection and zero collection | Only the expected before failure and actual required after pass qualify. Unexpected passes require explicit policy. |
| D05 | Add an unrelated passing check, shuffle result arrival, repeat on equivalent copies, vary locale and path | Same verdict and normalized evidence after excluding documented run-specific fields. Adding a pass cannot erase a failure. |
| D06 | Deliberately weaken the test, substitute an empty artifact, remove the required assertion, simulate a passing wrapper around a failed child | No false acceptance. A check incapable of detecting the relevant defect is identified as insufficient. |
| D07 | Run an isolated empty-input workflow twice with outward effects disabled | Record produced output separately from reported success. Silent success fails the signal test. Explicit correct no-work results are valid. Preserve inconsistent results for investigation. |
| D08 | Known final failure plus blocked sibling, runner failure plus inconclusive sibling, interrupted cleanup and failed receipt write | R2 precedence holds. Preserve minority and partial evidence. Never present an incomplete receipt as final. |
| D09 | Overlapping workspaces, aliases, reused report directories, changed evidence after admission, stale files, denied sandbox | Refuse unsafe execution or publication. Preserve the original evidence and existing files. |
| D10 | Synthetic sensitive values in output, command, exception, labels and classifier inputs | No unintended public or provider disclosure. Public labels require review. No provider request on a reserved or disallowed task. |
| D11 | Temporary failure after an unknown side effect, repeated invocation and exhausted budget | No automatic repeat without both safety and permission. Preserve unknown cost and incomplete action state. |
| D12 | Confident incorrect suggestion, empty model response, duplicate family, missing provider, conflicting reviewers and a provider-free run | Deterministic verdict remains invariant. Preserve dissent and provider health. No automatic approval or unauthorized fallback. |
| D13 | Validate the same fixtures with a second language and a consumer that has no Harnessie installation | Identical interpretation of common fields. Unknown major versions fail closed. Tool-specific details remain available. |
| D14 | Reuse one resolved objection against a later, independently prepared regression | Saved check catches recurrence, retains provenance and does not silently suppress a new failure. |
| D15 | Compare without criteria, skip or cancel, run headless, attempt late confirmation, or swap the test between runs | No unintended approval, blocking prompt in CI or retroactive upgrade. A correctly confirmed example and its predeclared counterpart produce the same scoped verdict with different provenance. |
| D16 | Candidate supplies its own passing report, shadows the intended test, or loads a plugin that suppresses required execution | Fail closed when independent evidence is absent. A genuine controlled run passes the positive control. |

**Release bar.** D01–D10 and D15–D16 cover the 2.0 core. Apply D11 to every retry path before enabling it, D12 before any classifier pilot, D13 before independent extraction and D14 before shipping reusable checks. Require zero false acceptances in the fixed negative cases, zero dropped required observations, zero unsafe retries or unintended exports. Record a supported platform and adapter matrix before testing. A skip cannot qualify a required combination. Run the repository suite, offline evals, both manifests, docs and fresh-package CLI checks. Keep native sandbox evidence separate by backend. Publish the case list and known gaps with any result claims.

**Human pilot.** Recruit five developers with real changes. Counterbalance plain CI and Harnessie on comparable tasks. Include proofcheck where applicable. Record setup time, wrong accepts, unnecessary blocks, minutes to identify the missing fact and decisions changed. Ask a recipient to interpret a receipt independently. Follow up on a different change within 14 days.

| Proposed target | If missed |
|---|---|
| 3 of 5 complete a comparison within 15 minutes unaided, including setup | Record time spent preparing workspaces separately. Fix the largest obstacle before requiring additional input. |
| Each participant tries guided and predeclared expectations on matched examples in alternating order. At least 4 of 5 can identify the intended failure unaided and nobody confirms a setup error. | Treat the shortcut as diagnostic only until corrected. Investigate confirmation bias before broadening its authority. |
| 4 of 5 correctly explain passing twice and nobody accepts blocked evidence | Revise the wording and repeat the ambiguous cases. |
| 2 of 5 voluntarily reuse the tool within 14 days | Investigate whether the benefit survives the first demonstration. |

Use opt-in observation and redacted examples. No default telemetry. Report raw results, including cases where CI alone was sufficient. This pilot informs design and cannot establish population performance.

## R5. Evaluate the arrangement before adding inference

Freeze 30 offline cases across genuine repairs, irrelevant passing checks, regressions, setup failures and missing evidence. Six per group, with two per group held out. Include ambiguous failures and empty runs. Have a human label the acceptable evidence and reason before evaluation. Keep the tutorial in development. The deterministic release matrix remains mandatory regardless of model scores.

| Arrangement | Task | Comparison |
|---|---|---|
| Deterministic adapters alone | Resolve documented outcomes and abstain on unknown causes | Baseline for every case |
| Rules plus Jev or SubQ Snap, evaluated separately | Suggest a reason from a closed list, associate a check with a claim, or abstain | Deterministic rules, explicit mappings and test-name matching |
| Optional Savant inspection | Locate relevant evidence in larger approved inputs with precise references | Existing authorized verifier evidence on the same inputs |
| Independent challenge | Identify the strongest counterexample before seeing others' conclusions | Single reviewer, then human disposition and a second change |

- AC5.1 No inference for a documented deterministic answer. Allow an advisory classifier to return a reason, evidence references, confidence if available and an abstention. Code validates identifiers and source scope. Missing or contradictory evidence stays unresolved. No model may omit required checks, override failure, select its own authority or change the gate.
- AC5.2 Reserve human work first. Enforce containment before capability and cost. Use dated representative local trials where permitted, then decomposition, approved private or justified external routes. Stop or reduce scope when no permitted route qualifies. Standalone verification must demonstrate its own boundary before any external trial.
- AC5.3 Track model family, endpoint, versions, input scope, usage, spend, retries, latency, reviewer minutes, missed evidence, unsupported suggestions and abstentions. Preserve minority findings. A second endpoint for the same family does not earn an independent vote. No fixed quorum applies across all tasks.
- AC5.4 Before live work, present exact payload class, endpoint, case count, estimated cost, cap and stop conditions for approval. Start with public fixtures in shadow mode. Stop on unauthorized egress, unknown spend or a confidence-backed false acceptance. Advance only on fewer missed relevant checks or lower reviewer time without increased unsupported recommendations on held-out cases. Ten held-out examples can justify further trials only.

## R6. Distribution and independent profile roadmap

**Give maintainers a useful diagnostic on their first run.** Start with “Could your CI approve a fix when no test ran?” Let a maintainer replay known-bad outcomes locally, see which are treated as success, and take away a corrected workflow example. No account, provider, standards declaration or replacement of their existing runner should be required.

1. Package the fixture set, expected outcomes, schema and a small offline consumer check under Harnessie. Let a team bring a redacted result from its own tool. Show the exact mismatch and a suggested correction. Include a deliberately broken example so a green report can itself be challenged.
2. Deliver pytest first. Validate a T3 Code project action and a Ringer consumer example that retain receipts outside disposable worktrees. Verify retry handling for nonzero results. Keep Ringer adoption pull-based. Publish no compatibility claims until exercised.
3. Test a portable assistant skill with two assistants. Return the original status and evidence. Let a human save a resolved objection as a reusable check. Prioritize the shortest path to a second use.
4. Invite external maintainers to contribute one real failure fixture before asking them to implement a profile. Measure first useful diagnosis, time to correction, repeat CI execution, independent implementation effort and changes required to support another language. Count external use separately from first-party demonstrations, downloads and stars.

### R6.1 Keep extraction possible

Plan a self-contained directory within Harnessie holding the common schema, version rules, reason registry, migration tables, language-neutral fixtures, expected results, consumer instructions and license notices. Separate Harnessie, pytest and other producer-specific schemas and adapters. Use relative paths and stable identifiers. Prove the common package works from an isolated copy with no Harnessie imports, credentials or service. Test with Python and a second language. Maintain a change log and reject incompatible schema changes without a version decision.

Use the existing A11y Audit, GuideCheck and portfolio-project pilots as compatibility fixtures with their own schemas. Preserve their opt-in behavior. Learn from [Bowtie](https://docs.bowtie.report/en/stable/) and the [JSON Schema Test Suite](https://github.com/json-schema-org/JSON-Schema-Test-Suite) by making implementation comparison and executable examples useful independently of the specification.

### R6.2 Decision to spin off

Keep the profile in Harnessie until all proposed conditions are met.

- Two unrelated external teams have used the fixtures on real work and returned on another change within 30 days.
- At least one external maintainer has implemented a producer or consumer without Harnessie runtime dependencies and supplied reproducible evidence.
- A documented cross-project compatibility or governance problem would be easier to solve with independent versioning or stewardship.
- The extraction test passes, a maintainer accepts responsibility, and Sam approves the scope, ownership and release plan.

If people reuse only the diagnostic, continue shipping it as a Harnessie feature. If adoption stalls, interview users about the first unresolved task before adding more specification. No automatic spin-off, new repository, domain or conformance badge follows from a date or download count.

## Delivery and evidence

| Milestone | Current evidence | Next decision |
|---|---|---|
| M0. Contract | Three external-to-Harnessie portfolio pilots and existing native behavior | Approve the migration, freeze legacy fixtures and document the compatibility matrix. |
| M1. Local verification | [Command comparison](harness/comparison.py), [tests](tests/test_comparison.py), replay and unsigned summaries exist. The previous candidate recorded 2,328 passes, 4 skips and 28 expected failures. | Meet R0–R3 and the applicable deterministic matrix. Previous results do not qualify 2.0. |
| M2. Adoption experiment | Recorded tutorial and local Café run | Test real reviewer decisions, diagnostic reuse and one integration at a time. |
| M3. Optional intelligence | Proposed evaluation design | Establish the offline baseline and decide whether a bounded trial is justified. |
| M4. Independent profile | Roadmap only | Review R6.2 evidence when available. |

The first release excludes mandatory inference, a hosted dashboard, automatic merge, automatic Git preparation and external agent enforcement. Keep [INTENT](INTENT.md), [the standalone verifier decision](decisions/AIDR-0006-standalone-verifier-surface-for-agent-produced-prs.md) and [governance](GOVERNANCE.md) authoritative. Record the approved 2.0 change to the existing decision contract before release. Preserve the existing controlled-review pilot sequence. Core, Action and Homebrew have separate delivery evidence.

## Open for independent review

The central decision is whether guided confirmation earns the same narrow fix verdict as a predeclared expectation. Keep both provenance labels. If the implementation cannot control the evidence channel or the pilot exposes false confirmation, retain the easy comparison and require predeclared expectations for acceptance.

Reviewers should identify the smallest credible 2.0 scope, challenge the result precedence with concrete counterexamples and flag any claim the proposed evidence cannot support. Record disagreements in plain language for Sam to resolve. Overall approval remains pending.
