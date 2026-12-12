# Would the test have caught the bug?
Experimental source checkout for Harnessie 1.6. Start with a small, trusted Python project. The comparison runs code. Review the test, the changes, the project interpreter and installed packages first.
## Read a receipt without installing anything
Open the [Café receipt](receipt.md) alongside its [recorded JSON](valid.json). Match the invocation ID before reading them together. The ID helps spot mismatched files. It cannot authenticate the sender or establish freshness.

| Check | Question | What the receipt shows |
|---|---|---|
| check-1, target | Does Café au lait become `cafe-au-lait`? | The assertion failed twice on the original and passed twice on the candidate. |
| check-2, guard | Does Black Coffee still become `black-coffee`? | The formatting example passed twice on each version. |

Both tests came from the candidate and ran unchanged on both versions. A shared test was already identical on both sides. The check IDs keep project paths and test names private. Review the [example source](demo.py) to see the exact inputs and assertions.

Read the evidence, run and receipt columns together. A demonstrated transition can still have a failed run if cleanup fails. A confirmed rejection can survive a failed run. Neither permits acceptance. If the terminal reports that the receipt was not saved, any file already at the destination belongs to a different attempt.
## Run the example
From the Harnessie source root, use a Python environment with the development dependencies and an admitted sandbox. This creates a disposable Git project, commits its original implementation there, and leaves an uncommitted fix and a new test file. The example writes the receipt outside the disposable project. Use a fresh destination for each run.
Literal
```bash
python3 examples/compare-pytest/demo.py --report-dir "../cafe-$(date +%s)"
```
The selected example expects Café au lait to become cafe-au-lait. The original drops the é. The guard checks spacing and lowercasing on Black Coffee. Inspect [the code](demo.py) and the [recorded result](valid.json). Other languages and customer requirements remain unassessed. The original [1.5.1 walkthrough](../verify-first-trial/tutorial-run-2026-11-25.md) uses unittest.
## Try a local change
Run from the Git root with this source version installed. Use an existing project Python with pytest. A separate pipx environment may lack project dependencies. Supply the interpreter path without resolving its virtual environment link.
Replace: PROJECT_PYTHON -> path to the trusted project Python executable.
Replace: NODE_ID -> one relative test path and function joined with a double colon.
Customize
```bash
harnessie compare --base HEAD --python "PROJECT_PYTHON" -- pytest "NODE_ID"
```
- The default candidate includes tracked working bytes and deletions. An unstaged edit wins over the staged version. Only explicitly selected untracked test files are included. A candidate-only test file is copied unchanged to both sides. Keep the implementation in a separate tracked module. An existing selected file must match the baseline byte for byte.
- Add options before the separator. Use `--candidate REF` for a committed candidate, repeat `--guard NODE_ID` for required regression checks, or set `--report-dir PATH` to a new folder with an existing parent outside the project. The default is a unique sibling of the Git root. Standard error shows the private preview and destination. The command never prompts or installs dependencies.
- Each check uses a separate pytest process and a fresh copy. On apparent improvement or a candidate assertion failure with usable baseline evidence, both sides repeat in reverse order, including eligible guards. A blocked check stays incomplete and does not get a second chance when another check repeats. The network is denied. Home, temporary storage and cache paths are private to the attempt. Pytest option inheritance, third-party plugin autoload and the cache provider are disabled. Source is read-only. Checks needing writes must use temporary storage.
- Try a reproducing input when both sides pass. For setup problems, verify the interpreter has pytest and the project dependencies. For import errors inspect the expected and actual paths in the private evidence and remove path overrides. For changed tests or configuration, isolate a separate example under identical fixtures.
## If the comparison cannot start
Harnessie uses its own Python unless given `--python`. It never searches for or activates a project environment. To check a trusted interpreter before running the comparison, start outside untrusted project code. On Linux the sandbox has a private `/tmp`. Use an environment outside that directory.
Replace: PROJECT_PYTHON -> path to the Python executable in the trusted project environment.
Customize
```bash
"PROJECT_PYTHON" -I -m pytest --version
```
If pytest is missing, choose a prepared environment with the project dependencies. A missing executable, a launch failure and a missing pytest installation are separate diagnostics. With `--json`, recovery instructions go to standard error.

Keep configuration identical across both versions. The adapter explicitly selects one node per run under its own configuration. It accepts unchanged `setup.cfg` and `tox.ini` without pytest sections. The only supported pytest setting in `pytest.ini` is `[pytest]` with `testpaths = tests`. In `pyproject.toml` the corresponding form is `[tool.pytest.ini_options]` with `testpaths = ["tests"]`. These settings specify the search location for an untargeted run. The comparison still uses the named node. Options that change collection, imports or execution are outside this probe.

A candidate-only test module can begin with a docstring followed by imports and test functions. Keep implementation code in a separate tracked file. For projects with executable files, links or unsupported configuration, isolate a smaller reproducer. Do not strip controls from the original project to obtain a pass.
## Did the assertion run?
Keep the selected test unchanged and put each Python `assert` on its own line in the selected function. The adapter records which of those lines the original reached. A passing candidate must reach them too. This catches a test that returns early on the proposed change, even when pytest reports a pass. A failure inside a helper, an assertion sharing a line with another statement or interference with the Python trace hook can leave the comparison inconclusive.
The trace runs only in the disposable Python process. It observes line execution in the selected function. It cannot prove which operands were evaluated, how often an assertion mattered or whether the test expresses the requirement. A debugger or coverage tool already using the same trace hook can prevent this check. Skips, deselection, expected failures and unexpected passes cannot establish the transition.
## When a run stops
Timeout, stream overflow, cancellation, a terminating signal or failed snapshot cleanup stops further launches. Inspect the operational errors and the attempts that actually ran. A completed independent rejection still returns 1. An interrupted or incomplete comparison without that rejection returns 2. No automatic retry or increase in limits follows.
- For `check_selection`, confirm that the reviewed test is present and enabled, and check for early returns.
- For `review_limits` or `review_stop`, inspect the private run record for the affected stream, deadline or process termination. The controller can record cancellation without a native exit when it did not receive one.
- For `inspect_cleanup`, check the affected temporary path and error in the private evidence. Verify that the directory belongs to this invocation before taking any cleanup action.
## What a recipient can check
Share only reviewed `receipt.md` and `receipt.json`. Keep standard error and the entire `private/` directory local. They can contain paths, input names, logs and sensitive data. These unsigned observations cannot authenticate a hostile project. A hard-coded answer can pass the selected example.
| Exit | Meaning |
|---|---|
| 0 | Same call assertion failed twice on the original, target passed twice on the candidate, guards held, receipt persisted |
| 1 | A required candidate assertion repeatedly failed under admissible conditions. An independent operational failure can coexist. |
| 2 | No demonstrated transition, incomplete evidence or delivery failure without an independent rejection |
Use `--json` for a single terminal record. Send a fresh, nonsecret challenge using `--nonce` and verify it, the process exit, expected checks, input digests, predicate and persistence. Absence of a challenge leaves replay unresolved. The gate reports behavioral evidence separately from receipt delivery. A lost pass returns 2. A surviving rejection returns 1. Strict consumers block either. An operationally failed run is unscored even when it contains a rejection. The legacy command comparison and verifier remain separate.
## Read the result from Node
The [JSON Schema](result.schema.json) checks structure. The [Café consumer](consumer.mjs) admits only the exact reviewed Café success fixture, with caller-supplied challenge and observed exit. Its fixture pins the producer and assertion fingerprint. A different environment may require review. The [invalid example](invalid.json) claims success without a persisted receipt.
For other reviewed comparisons, copy [interpret.mjs](interpret.mjs) and [result.schema.json](result.schema.json) together. Call `interpretComparison(stdout, exit, expected)` with the entire stdout string and the actual process exit. Prepare `expected` independently before the run. Include the producer version, a fresh single-use nonce, the complete request with all four digests, dirty state and test sources, and the ordered check IDs and roles. See the [caller fixture](../../tests/test_compare_consumer.py) for an example. Never copy expectations from the result being checked.
The reader checks import evidence, native exits, assertion fingerprints and repeat counts before interpreting the target and guards. It rejects duplicate JSON keys, incompatible records and mismatched requests. A missing request or challenge cannot establish identity. A valid record can still block acceptance. Check `allow` explicitly.
| Observed outcome | allow | score |
|---|---|---|
| Demonstrated transition, guards preserved, complete delivery | true | 1 |
| Rejection with no operational error | false | 0 |
| Rejection with an operational error, including lost delivery | false | null |
| Inconclusive, unavailable, lost success or invalid input | false | null |
A null score means leave the attempt unscored. Never reuse an earlier score. These checks grant no authority to merge or deploy. Run both sets of controls using Node 18 or newer without installing Harnessie.
Literal
```bash
node examples/compare-pytest/check.mjs
node examples/compare-pytest/check-results.mjs
```
## Check the Café receipt from a POSIX shell
From this source checkout, use a trusted Python 3.11 or newer with the development dependencies. The [shell caller](check-cafe.sh) creates a new private directory, issues a fresh challenge, records stdout and preserves nonzero producer exits. The [independent reader](read_cafe.py) runs with the standard library only. It compares the actual zero exit, challenge, full terminal object and delivered JSON against the reviewed `valid.json` fixture. A mismatch after exit zero returns 2.
Literal
```sh
sh examples/compare-pytest/check-cafe.sh "../cafe-check-$(date +%s)" python3
```
Keep the caller, reference fixture and reader under the recipient's control. This reader is intentionally limited to the recorded Café success, including its producer version and assertion fingerprint. Use the Node interpreter for other reviewed comparisons. This example does not implement the separate experimental `posix-json-v1` contract. Harnessie preserves native exits 0, 1 and 2.
## When the runner and the report disagree
The portable result preserves each native exit or signal separately from Harnessie’s decision. The adapter checks the process exit against the structured report, the pytest session status, and the recorded phase outcomes. A [pytest exit](https://docs.pytest.org/en/stable/reference/exit-codes.html) alone cannot establish that the selected function ran.
| Evidence | What to inspect |
|---|---|
| Exit 2 | Check collection errors and interruptions separately. The record cannot identify who stopped a run. |
| Exit 3 or 4 | Inspect the private runner log for internal errors, invocation issues or missing dependencies. |
| Exit 5 | Confirm the requested node was collected. |
| Exit 6 | Check the configured warning threshold and warning count. A hook can also supply this exit without exceeding a limit. |
| Other exits or signals | Inspect the native status and the private log. No pass or assertion failure is inferred. |
| Plugin, discovery or execution override | Check the plugin origins, selected callable, import mode and configuration in the private evidence. Remove the override or supply an independent example. |
| Report conflict | Compare the private phase observations, logged outcomes, session exit and process exit. Repeat only after resolving the discrepancy. |
The experimental policy permits pytest’s own plugins and snapshot conftest files. It refuses project hooks that can claim the test call or execution loop without running the example. A project with intentional customization can therefore be inconclusive. These checks cover observable disagreements. They cannot authenticate arbitrary Python running inside pytest. The stronger adapter changes the policy digest. The example consumer refuses results bearing the previous digest.
## Tested environments
On December 11, 2026, the [comparison controls](../../tests/test_pytest_compare.py) ran from revision `0e23bf2` on macOS arm64 with Seatbelt and CPython 3.13.9. Each environment used the same dependency versions except for pytest. Counts cover the comparison controls only.
| pytest | Passed | Skipped | Installed wheel with an editable project |
|---|---:|---:|---|
| 8.0.0 | 73 | 1 | Passed |
| 9.1.1 | 74 | 0 | Passed |
| 9.2.0 | 74 | 0 | Passed |
Pytest 8.0.0 lacks the native warning-limit exit. That control remains unqualified on 8.0.0. The separate control for a hook returning a custom 6 passed on all three versions.
The Node consumer accepted the same Café example from all three interpreters. In two repeat controls with identical inputs, pytest 8.0.0 rendered assertion details differently from both 9.x versions. The decisions agreed, but the assertion fingerprints differed. Keep the same runner across a comparison. Treat a fingerprint mismatch as a reason to inspect the private evidence before drawing conclusions about the underlying behavior.
### Linux comparison and portable reader
An isolated Ubuntu 24.04.4 arm64 Colima guest ran CPython 3.12.3, bubblewrap 0.9.0 and Node 18.19.1. The default guest denied the required namespace operation. These results apply to a guest with a temporary AppArmor profile permitting user namespaces for bubblewrap. The guest-wide restriction stayed enabled.
Bubblewrap reported 143 for both SIGTERM and an ordinary exit 143. The comparison now observes the direct child inside a private PID namespace and checks its status against the launcher. Two additional controls cover a custom pytest exit 143 and an abrupt numeric exit 143. Only the signal case stops subsequent launches on that basis.
| pytest | Linux comparison controls | Linux reader controls |
|---|---|---|
| 8.0.0 | 75 passed, 1 warning-limit skip | 7 passed |
| 9.1.1 | 76 passed | 7 passed |
| 9.2.0 | 76 passed | 7 passed |
The [reader controls](../../tests/test_compare_consumer.py) exercise the standalone fixtures and CLI help plus six real comparisons, including a failed delivery over an existing receipt. These observations cover only the listed environments.
## Project limits
Use simple flat or src layouts with direct imports and top-level test functions in test_*.py. Each selected file must reference an identifiable project module. Dynamic loaders, namespace packages, compiled code, custom discovery, executable files, links, submodules, large trees and changed fixtures are outside the probe. The limits are 4,096 files and 32 MiB per source tree, 30 seconds per attempt and 50,000 captured bytes per stream. Known credential paths and patterns are refused. This is not exhaustive secret discovery. Keep private data out of the project. In-process hooks can affect their own report. Repeated agreement cannot prove determinism or generalization.
