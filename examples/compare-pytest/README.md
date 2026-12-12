# Would the test have caught the bug?
Experimental source checkout for Harnessie 1.6. Start with a small, trusted Python project. The comparison runs code. Review the test, the changes, the project interpreter and installed packages first.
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
The [JSON Schema](result.schema.json) checks structure. The [Node consumer](consumer.mjs) admits only the exact reviewed Café success fixture, with caller-supplied challenge and observed exit. Its fixture pins the producer and assertion fingerprint. A different environment may require review. It is an illustrative consistency check, with no authority to merge or deploy. The [invalid example](invalid.json) claims success without a persisted receipt. Run the portable controls without installing Harnessie.
Literal
```bash
node examples/compare-pytest/check.mjs
```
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
Pytest 8.0.0 lacks the native warning-limit exit. That control remains unqualified on 8.0.0. The separate control for a hook returning a custom 6 passed on all three versions. These observations cover only the listed combinations. Linux bubblewrap remains unqualified.
The Node consumer accepted the same Café example from all three interpreters. In two repeat controls with identical inputs, pytest 8.0.0 rendered assertion details differently from both 9.x versions. The decisions agreed, but the assertion fingerprints differed. Keep the same runner across a comparison. Treat a fingerprint mismatch as a reason to inspect the private evidence before drawing conclusions about the underlying behavior.
## Project limits
Use simple flat or src layouts with direct imports and top-level test functions in test_*.py. Each selected file must reference an identifiable project module. Dynamic loaders, namespace packages, compiled code, custom discovery, executable files, links, submodules, large trees and changed fixtures are outside the probe. The limits are 4,096 files and 32 MiB per source tree, 30 seconds per attempt and 50,000 captured bytes per stream. Known credential paths and patterns are refused. This is not exhaustive secret discovery. Keep private data out of the project. In-process hooks can affect their own report. Repeated agreement cannot prove determinism or generalization.
