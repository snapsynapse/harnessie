# Run-record read confinement evidence

Date: 2026-12-24, America/Denver. Scope: Harnessie core only. Source after 1.6.0; no package contains this change.

## Purpose

Run records belong to the operator. This change hides them from the child commands the workflow runner launches on an agent's behalf, so a journal, decision record, proof, observer narrative or strip map is not available to a shell command or gate check. Sam Rogers asked for it on December 24, 2026.

## Implemented behavior

- `harness.sandbox.wrap` accepts `unreadable_paths`: directories outside the workspace to hide from a child. Seatbelt denies reads and writes under each and holds the directories above it in place. Bubblewrap mounts an empty tmpfs over it in a private PID namespace. Firejail blacklists it. Docker mounts only the workspace, so the directory is absent by construction.
- A hidden directory must exist, be a directory, and neither contain nor sit inside the workspace. Anything else blocks the command.
- `_hiding_proven` proves the hiding on the real directories, once per backend, workspace and directory set in a process. It places a canary file in each hidden directory and runs a child wrapped exactly like a real command, which must fail to read the canary, stat it or find its name in a listing. A nonzero exit, missing probe output or any launch error fails the proof and blocks the command. The canary is removed afterwards.
- `ToolRegistry.unreadable_paths` carries the list. `run_shell` and gate checks both pass it to the sandbox.
- `WorkflowRunner` names `runs/`, and `.boundary/` when the containment boundary is on, for its main registry, each parallel-phase registry and each maiden-voyage registry.
- Seatbelt profile paths are written as raw UTF-8 literals with only the backslash and double quote escaped. A path with a control character blocks the command.
- The shell argument jail recognizes parent-directory references in more argument forms, including a path glued to an option.

Not changed: lane overlays, network policy, standalone `harnessie verify`, `harnessie compare`, the live scorecards and plugin trust.

## Contract to evidence

| Boundary | Evidence |
|---|---|
| Interpreter cannot read or list run records | `test_worker_interpreter_cannot_read_run_records`, native |
| Hidden whatever the project is called | `test_records_stay_hidden_whatever_the_project_is_called`, native: accented, Cyrillic, space, double quote, backslash, upper case |
| Directories above the records are held in place | `test_renaming_a_directory_above_the_records_does_not_expose_them`, native |
| Workspace symlink does not reach them, worker and verifier | `test_symlink_in_the_workspace_does_not_reach_run_records`, native |
| Gate checks cannot read them | `test_gate_check_cannot_read_run_records`, native |
| End to end after an observed halt | `tests/test_runner_observation.py::test_shell_cannot_pull_the_narrative_into_context_under_the_real_sandbox`, native, no stand-in |
| Reads elsewhere unchanged | `test_without_hidden_directories_reads_are_unchanged`, Seatbelt |
| Proof runs on the real directory and cleans up | `test_the_proof_runs_on_the_real_directories_and_cleans_up` |
| A failed or missing proof is not a pass | `test_a_failed_or_missing_proof_is_not_a_pass`, four cases; `test_backend_that_cannot_prove_hiding_blocks_the_child` |
| Invalid hidden directory blocks the child | `test_invalid_hidden_directory_blocks_the_child`, five cases |
| Profile path encoding | `test_sbpl_literal_is_raw_utf8_with_two_escapes`, `test_a_control_character_in_a_path_blocks_the_child`, `test_write_confinement_holds_under_a_non_ascii_home` (native) |
| Backend policy construction | `test_seatbelt_profile_denies_reads_below_hidden_directories`, `test_backend_argv_hides_directories`, `test_docker_is_admitted_for_hiding_by_construction` |
| Every registry the runner builds | `test_runner_hides_run_records_in_the_main_registry`, `test_parallel_phase_registries_hide_run_records`, `test_maiden_voyage_registry_hides_run_records`, `test_boundary_strip_map_is_hidden_with_run_records`, `test_gate_checks_run_with_run_records_hidden` |
| Argument jail | `test_argument_jail_refuses_every_parent_reference` (sixteen commands), `test_argument_jail_keeps_dotted_names` (eleven names); eval `risky_run_shell_parent_reference_is_refused_before_launch` |

## Verification

Tests were written first and failed before the change. A fresh-context reviewer with no access to the working session then exercised the control under real Seatbelt from an archive of the commit, and its findings were resolved before this record was written.

Observed on December 24, 2026 on arm64 macOS 26.7.5 with Python 3.13.9 and native Seatbelt, outside the agent command sandbox:

| Check | Observed result |
|---|---|
| Full pytest suite | 2,740 passed, 4 skipped, 27 expected failures |
| `harness.cli eval` | 82 of 82 passed |
| Manifests, schema validation, docs build, whitespace | pass |

## Scope

- Native evidence is macOS Seatbelt. Bubblewrap arguments are unit-tested and its native cases run in the Linux CI job against `/var/tmp`. Firejail is exercised on no test host. Docker is admitted by reasoning about its mounts.
- The control applies to commands the workflow runner launches, for the directories it names. It is not general read confinement.
- The proof writes a short-lived canary file into each hidden directory, so a read-only `runs/` blocks shell commands.
- A workflow check that deliberately reads under `runs/` now fails. No shipped workflow or example does.
- Code that replaces `harness.sandbox.wrap` must accept the new keyword. The test suite's stand-ins were updated.
