# PRD-001 | How do we know the AI fixed it?

Harnessie 1.6 experimental • Draft 5 • 2026-12-11 • Sam Rogers, Snap Synapse LLC

**Approved by Sam Rogers on 2026-12-11.**

## Decision in one page

**For 1.6 only**, design the first five minutes for an individual developer checking an AI coding agent's local, often uncommitted change. The developer chooses a test and asks whether it would have caught the original problem. A maintainer, teammate or client can inspect the resulting receipt without installing Harnessie.

This choice governs the 1.6 CLI defaults, tutorial, recruitment and pilot metrics. It leaves [Harnessie's broader product positioning](INTENT.md) intact, including the on-ramp for non-developers and governed multi-agent work. Revisit the first adopter when planning the next release. Evidence from this developer cohort cannot establish what other audiences need.

**What ships.** An experimental local pytest comparison, a readable receipt, a portable JSON result, and a worked example. Keep the native 0/1/2 exit codes. No account, model, written acceptance criteria or migration to Harnessie's orchestrator is required.

**What earns success.** A selected test fails at the same assertion twice on the original and passes twice on the proposed version. All required regression checks hold. The receipt states the observed behavior and what remains unknown. A person decides whether that behavior satisfies the requirement.

**What we learn first.** Distribution is the primary constraint Sam identified. Test whether developers we reach can obtain a useful result on a real change and choose to repeat it. Start with a no-install example and a supervised pilot. Measure setup separately from value.

**What runs alongside it.** Jev, SubQ Snap and Savant experiments have their own near-term plan and budget. Their results cannot change a comparison verdict or block 1.6. Interoperability remains a core requirement even if no model or external profile is ever adopted.

## The first experience

A developer asks an agent to preserve accented letters in article URLs. The suite passes. Would those same tests have passed yesterday? The developer selects the example they care about and compares the working change with HEAD.

| Selected check | Original | Working change | Interpretation |
|---|---|---|---|
| Keep the e in Café | Got `caf-au-lait` twice | Got `cafe-au-lait` twice | This test caught a change. |
| Basic formatting | Passed twice | Passed twice | Existing examples still pass. |

> The accent test failed twice before the change and passed twice afterward. The formatting checks passed on both versions. Other words and languages were not assessed.

This is the proposed 1.6 demonstration. The [recorded 1.5.1 tutorial](examples/verify-first-trial/tutorial-run-2026-11-25.md) uses unittest and a different sequence. Keep that evidence labeled. Provide a pytest example for the live demonstration and the [recorded replay](docs/try.html) for someone without a project.

A useful result can also be “This test already passed on the original. Try an input that reproduced the problem.” Track when that observation changes a developer's next action.

## R1. Start where the developer works

1. The proposed invocation is `harnessie compare --base HEAD -- pytest tests/test_slug.py::test_accents`. One target test is enough. Optional guards protect existing behavior. Default to the working change. Support an explicit committed candidate and retain the prepared-directory path for controlled trials.
2. Preview the resolved sources, selected tests, interpreter, temporary writes, data destination and exclusions. Compare the actual working files, including tracked edits and deletions. Explain that an unstaged edit supersedes staged content at the same path. Include an untracked test only when explicitly selected. Never silently add ignored files, credentials or unrelated untracked files.
3. Create fresh disposable snapshots without checking out branches, modifying the index, stashing or installing dependencies. Verify the snapshot matches the reviewed inputs. Stop on source drift, unsafe aliases or unsupported inputs that affect the test. Name what the user can do next.
4. If the test exists only in the candidate, offer the same reviewed test on both sides. Label its source. Identify changed fixtures, discovery settings and plugins. Never copy the proposed implementation to the baseline as part of the test. If the test cannot be separated, request an independent example.
5. Start with pure-Python flat and `src/` layouts. Allow an explicit project interpreter. Verify pytest availability there. A pipx installation of Harnessie alone does not supply the project's test environment. For editable installs, try a scoped, offline snapshot import path first. Verify the actual loaded target modules on every attempt. Refuse an external or unknown origin with a private diagnostic and a remedy. Document unsupported layouts before claiming support.
6. Keep network access denied and use the existing admitted sandbox. Isolate home, temporary files and caches per attempt without weakening protection of the real home directory. Do not inherit user pytest options. Headless runs never wait for prompts. Keep evidence outside disposable copies.

**Pilot question.** Can someone with an existing project environment get a useful answer in five minutes? Measure from the first instruction, including setup. This is a design target until observed.

## R2. Decide what the evidence supports

Run each side once. If the first pair suggests a qualifying transition, repeat both sides from fresh snapshots before awarding success. Repeat the guards with the target. Record actual attempt counts. Stop early on terminal containment or cleanup failure. Matching repeats reduce uncertainty and do not establish that a test is deterministic.

| Original | Proposed | Result for the selected predicate |
|---|---|---|
| Same call-phase assertion failure twice | Same target passes twice | Transition demonstrated, subject to every required guard |
| Pass | Pass | Guard preserved. For a target, no improvement demonstrated. |
| Any valid baseline | A required assertion reliably fails, including the same failure as before | Rejected |
| Setup, import or fixture failure | Pass | No demonstrated transition. Identify the setup problem. |
| Repeats disagree on either side | Any | Inconclusive for the affected test. Keep every observation. |
| Collected cleanly | Candidate breaks collection | Reject only a demonstrated candidate regression. Otherwise record the unresolved cause. |
| Any | Missing, skipped, deselected, expected failure or incomplete execution | No qualifying pass. Report any independently proved policy violation. |
| One or both sides time out | No usable behavioral result | Inconclusive for behavior. A separately declared and proven limit violation can reject that policy. |

A generic command pair can show command outcomes only. Keep the existing `verify` checks-only scope. No guided click, model judgment or inference from a command name can upgrade an old receipt. Saved expectations and stronger requirement-level claims are later work.

### How multiple results combine

Apply these rules in order. Keep the operational result and the evidence decision separate.

1. Discard observations whose evidence is compromised. A runner-level crash invalidates that process's apparent results. A separate completed process survives only if it did not share the compromised dependency or evidence channel. Preserve invalidated observations as diagnostics.
2. A surviving confirmed rejection returns 1, even when an independent sibling is blocked or receipt delivery fails. Record both facts. A rejection with an operational error must never be softened to advisory success.
3. Otherwise return 2 for any required operational failure, missing receipt, untrusted observation, instability or insufficient evidence. Use `not_evaluated` when no admissible evaluation occurred and `inconclusive` when some evidence exists.
4. Return 0 only for a complete, persisted comparison where every selected target demonstrates its transition and every required guard passes. Passing guards cannot compensate for an unproved target. A guard already failing on the original cannot demonstrate preservation. Distinguish an existing failure from a new regression.

### Assurance boundary

The adapter checks test identity, configuration, import origin, collection, phase, runner exit and a fresh structured report. It targets ordinary mistakes and misleading automation. Candidate-controlled Python can influence its own process. Neither a sandbox nor an internally consistent report authenticates arbitrary hostile code. A hard-coded Café answer may satisfy this example. Always label generalization as unassessed. For stronger assurance, the recipient controls the test environment and independently chosen checks.

## R3. Make the evidence portable

Keep native `verify` semantics. For `compare`, 0 means the stated transition was demonstrated, 1 means confirmed rejection and 2 means unable to establish the requested result. Preserve the original runner status separately. No exit code authorizes human acceptance, merge or deployment.

### Two views of one result

The **portable result** is a small versioned JSON object readable without Harnessie. Generate the readable receipt from the same observations. In opt-in JSON mode emit one terminal object on stdout for every handled path where output is available. Send diagnostics to stderr. A consumer rejects missing, duplicate, incompatible, stale or contradictory output.

| Required group | Consumer needs |
|---|---|
| Identity | Schema and producer versions, command, invocation ID, finish time and caller nonce when supplied |
| Request | Baseline, candidate, reviewed test and policy digests, dirty state and test source |
| Decision | Actual process exit, operational status and stable error IDs, gate predicate, status and scope, generalization flag |
| Checks | Opaque ID, target or guard role, per-side attempts, phase, outcome, native exit or signal, reason, import origin within snapshot as true, false or unknown |
| Delivery | Whether the required receipt persisted and a stable next-action code when attention is needed |

The **private evidence** retains raw paths, detailed errors, runner and adapter versions, loaded-module identities, command details, input manifest, proof references and original logs. Exclude these from shared output by default. Review public labels. Explain limitations in human prose. Never require consumers to parse that prose.

Publish a schema and valid and invalid examples alongside the experiment. Validate process exit against the record, expected predicate, required IDs, caller challenge and input identities. Without a caller challenge, freshness against replay is unestablished. A digest checks consistency only.

Write required receipt files in a fresh staging directory and publish the complete set as one unit. On failure, expose no partial final set. Report `receipt_persisted=false` through the terminal channel if available. A lost pass returns 2. A surviving rejection returns 1. Never reuse a previous result.

**Consumer policy.** A strict CI consumer blocks both 1 and 2. Keep the legacy Action's advisory behavior outside required acceptance evidence. For Harbor, a clean rejection scores zero. An operationally incomplete trial remains unscored even when CI blocks on a surviving rejection. This distinction requires structured evidence. A legacy exit-only consumer cannot distinguish the mixed case. Clear prior reward state before each attempt and test reused directories.

### Pytest interpretation

Use [pytest's exit reference](https://docs.pytest.org/en/stable/reference/exit-codes.html) to cross-check structured results. Classify each attempt by the phase and evidence. The table applies before R2 combines attempts.

| Native exit | Treatment |
|---|---|
| 0 | Verify the required IDs actually ran and passed. |
| 1 | Distinguish call assertion failures from setup, teardown and fixture errors. |
| 2 | Inspect interruption and collection evidence. Do not infer user cancellation. |
| 3 | Runner or plugin error. Invalidate the affected process. |
| 4 | Identify invocation, configuration or dependency problems where supported. |
| 5 | No tests collected. No behavior established. |
| 6 | Warning limit exceeded on supporting versions. Check whether the policy changed. |
| Other or signal | Preserve the native observation. Withhold acceptance. |

Use the local pytest 9.1.1 environment for the first controlled probe. Test the supported 8.x floor and 9.2 series before claiming that range. Publish the combinations actually exercised.

## R4. Measure distribution before expanding scope

Use one primary channel for the first cohort. Through approved, opt-in developer contacts, reach people who recently used a coding agent on a Python bug fix. Offer the no-install Café comparison first, then invite a run on their own change. Ask what they would have done with ordinary CI and whether this result changed that action. Record the alternative they actually use, including an existing tool such as proofcheck. No default telemetry.

| Measure | Proposed signal | Response |
|---|---|---|
| Reach | 25 qualified offers, at least 5 acknowledged within 10 days | If lower, change the channel or message. Record unknown exposure separately. |
| Interest | Requests to try the tool divided by acknowledgments | If fewer than 2 of 10 want a trial, revisit the example and value proposition. |
| Activation | At least 5 real comparisons completed unaided within 15 minutes. Record the five-minute rate separately. | If fewer than half of at least 8 interested developers complete, address setup first. |
| Immediate value | At least 3 of the first 5 completers identify something useful beyond their usual checks | Record the specific discovery, review time and any incorrect acceptance. |
| Repeat use | At least 2 of the first 5 use it voluntarily on another change within 14 days of activation | If nobody repeats, investigate the substitute and pause expansion pending Sam's review. |

Hold an initial checkpoint on day 21 from the first approved offer. Give every participant their own full 14-day follow-up window. Mark incomplete windows as pending. Record whether a second relevant change arose. At 90 days review sustained use and channel performance. These are small-sample decisions, not statistical validation. Dates trigger no automatic work or retirement.

Ask a recipient to interpret a shared receipt separately. Track invitations generated by receipts as a second distribution hypothesis. The recipient is not counted as a developer activation. Developer interest in model experiments is a separate cohort.

## R5. Parallel research and interoperability

The companion experiment brief owns Jev, SubQ Snap and Savant preparation, bounded execution and scoring. Begin with inexpensive local controls and separate smoke inputs. Retain developer-facing examples even when deterministic rules win. No classifier may change an acceptance result. Research progress is independent of release readiness.

Keep the portable schema, reason definitions and fixtures usable without runtime imports or a mandatory provider. Compare them with existing POSIX/JSON pilots without claiming universal compatibility. Consider an independent profile only after two unrelated teams return on different changes, an unaffiliated consumer or implementation works independently, and a concrete compatibility problem warrants separate stewardship. Require a successful extraction test, an owner and Sam's decision.

## R6. What must pass

Before a supervised real-project pilot, exercise the following with synthetic fixtures. Use one declared supported environment. Require a failing control and a corrected case. Check the actual process exit, machine result and visible receipt together.

| ID | Control | Required observation |
|---|---|---|
| D04 | Café transition, both pass, both fail, setup error then pass | Correct scope and next action in all four cases |
| D05 | Flaky original, flaky candidate, reversed order, shared caches | Repeat both sides on improvement. Disclose inconsistent evidence. |
| D07 | Editable install resolves both attempts to the live checkout | Prove distinct loaded sources on supported layouts or refuse the claim. |
| D08 | Independent blocked sibling, same-runner crash, interrupted receipt publication | Preserve independent rejection, invalidate contaminated evidence, prevent stale success. |
| D09 | Dirty checkout, untracked test, overlapping paths, unexpected links | Capture only the reviewed inputs or stop. Preserve the source checkout. |
| D10 | Sensitive values in labels, errors and logs | Keep raw evidence private. No unapproved transfer. |
| D15 | Hard-coded answer passes the selected test but fails another input | Receipt explicitly limits the observation to the selected example. |

Before experimental release, add these checks on the declared support matrix.

| ID | Control | Required observation |
|---|---|---|
| D01 | Pinned Action, strict and advisory exits, Harbor success followed by an unscored run, mixed failure | Rejection never goes green. Incomplete trials have no current or stale reward. |
| D02 | Pytest 0 through 6, signals, malformed launch, unknown and customized exits | Preserve native cause and prevent unsupported verdicts. |
| D03 | Wrong nonce, stale digest, extra stdout, conflicting exit, help response | An independent consumer refuses each invalid record. |
| D06 | Changed assertion, deleted test, empty collection, skip, deselection or expected failure | Missing required execution never satisfies a transition. |
| D11 | Timeout, resource limit, cancellation or cleanup failure | No false pass, unapproved retry or escalation. |
| D13 | Consumer in a second language with no Harnessie installation | Interpret target versus guard, persistence, input identity and import checks consistently. |
| D16 | Discovery override, unexpected plugin, conflicting runner and report | Surface detectable interference and disclose residual limits. |

D12 belongs to the model experiment before live calls. D14 tests recurrence before any future saved-expectation feature. Neither gates the core 1.6 release.

Require zero false acceptances in the fixed negative set, no dropped required observations and no unintended exports. A skipped required combination cannot qualify. Run the repository suite, offline evals, manifests, docs checks and fresh installation. Record core, Action and Homebrew delivery separately. Report pilot findings and unresolved limits to Sam before any publication decision.

## Delivery and owner approval

| Stage | Scope |
|---|---|
| Now | Supervised comparison controls, distribution discovery and independent model experiments in parallel |
| Experimental 1.6 | Selected pytest transition, supported snapshots, receipts, portable JSON and worked example |
| Possible 1.7 | Saved expectations, guided setup, additional adapters or assistant integrations based on observed friction |
| Future 2.0 decision | Reconsider breaking changes when a demonstrated need exceeds the current contract |

The [existing prototype](harness/comparison.py) compares command outcomes in prepared directories. Its [tests](tests/test_comparison.py) do not establish these release criteria. Preserve [the existing verifier decision](decisions/AIDR-0006-standalone-verifier-surface-for-agent-produced-prs.md), [human authority](GOVERNANCE.md) and the separate controlled-review program. No automatic merge, hosted dashboard or new provider dependency is included.

Sam approved Draft 5 on 2026-12-11, covering the 1.6 implementation scope, evidence rules and pilot design. Pilot outreach, live provider spending, publication and downstream changes remain separate decisions. The individual developer focus applies only to 1.6.
