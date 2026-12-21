# Harnessie as a Harbor verifier

[Harbor](https://harborframework.com/) runs an agent against a containerised task and then runs a verifier that writes a reward. Both forms of this example use deterministic `harnessie verify --no-verifier` checks. The exit code alone cannot tell a clean rejection from a failed check with a blocked sibling.

| Process exit | Current evidence | Harbor reward |
|---|---|---|
| 0 | All supplied checks passed | `reward.txt` contains `1` |
| 1 | At least one check failed and every check completed | `reward.txt` contains `0` |
| 1 | A rejection survived an operational failure | No reward |
| 2 or other | Cannot verify or abnormal exit | No reward |
| Any | Report missing or empty, events missing, inconsistent or incomplete | No reward |

Use one writer per verifier directory. Before each attempt the example removes both `reward.txt` and `reward.json` and the previous diagnostic. It writes reports under fresh `harnessie-*` directories. Use the current `harnessie-verify.json` to locate the report and check `scored`. Old reports remain private evidence. Do not search for the last successful one.

The [shared scorer](tasks/calc-add-mean/tests/score.py) checks the ordered check events, pass flags, outcomes and `verify_done` exit against the current process. Harnessie writes `proofs/trace-metrics.json` after that event. A failure writing this file can also produce exit 1. The scorer requires a readable JSON object with an integer `model_turns` of zero. Blocked checks, timeouts, resource failures and incomplete proof delivery leave the trial unscored.

The shell example pins Harnessie 1.5.1. Version 1.4.1 lacks the required check outcomes. Keep the scorer with the task tests. The default CPython checks bypass cached workspace bytecode, including when a same-size edit retains the previous timestamp. Supply equivalent controls for custom checks.

Writing `0` for exit 2 would teach a policy that an unverifiable result is a failure to avoid, which is not what the task meant to teach. Harbor carries "no number" in two different ways, and the first real trials (see `audits/harbor-verifier-acceptance-2026-10-05.md`) showed both: a custom verifier returning `rewards=None` gives a completed trial with no score and no exception, while a `tests/test.sh` that writes no reward file makes Harbor's default verifier raise `RewardFileNotFoundError` and record an errored trial. Neither is a zero. OpenEnv's training path carries a verifier that never scored through as `reward=None`.

Only deterministic checks map to reward. The verifier model (`harnessie verify` without `--no-verifier`) is a judgment and is never used as a training signal here.

## Layout
```
examples/harbor-verifier/
  harnessie_reward.py      shared scorer loader, checks and verify command
  harnessie_verifier.py    HarnessieVerifier(BaseVerifier): host-side form
  tasks/calc-add-mean/     a Harbor task whose tests/test.sh is the in-sandbox form
    instruction.md
    task.toml
    environment/Dockerfile digest-pinned python:3.12-slim with uv and bubblewrap
    solution/solve.sh      oracle answer
    tests/claims.md        the acceptance claims harnessie verifies against
    tests/test.sh          runs harnessie verify inside the sandbox
    tests/score.py         checks current evidence and publishes a complete score
```
## Form A: host-side verifier (recommended)

Harbor's custom verifier interface runs `verify()` in the Harbor process. `HarnessieVerifier` downloads the agent's workspace from the environment, runs `harnessie verify --no-verifier` on the host under Harnessie's own OS sandbox (Seatbelt on macOS, bubblewrap or firejail on Linux), writes the reward files into the trial's verifier directory, and returns the mapped `VerifierResult`.

Literal
```bash
PYTHONPATH=examples/harbor-verifier harbor run -p examples/harbor-verifier/tasks -a oracle -e docker --verifier harnessie_verifier:HarnessieVerifier
```
`-a oracle` runs the task's own solution so the verifier is exercised against a known-good workspace. Replace `-e docker` with any Harbor environment type you have (`apple-container`, `podman`, `e2b`, `modal`). Kwargs: `--verifier-kwarg checks="cmd one ;; cmd two"`, `workspace=/app`, `claims=tests/claims.md`, `python=/path/to/python-with-harnessie`.

This is the form that fits Harnessie's security model: the OS sandbox is the host's, nothing extra is needed inside the task image, and the verifier never shares a process with the agent.

## Form B: in-sandbox `tests/test.sh`

The portable Harbor shape: `tests/test.sh` runs inside the task container after the agent, installs the pinned `harnessie` release with the image's `uv`, runs `harnessie verify --no-verifier` with the task's checks, and passes the report and process exit to the shared scorer.

The [task image](tasks/calc-add-mean/environment/Dockerfile) pins its base image and uv by digest. Dependabot proposes updates to both. `tests/test.sh` downloads no installer. In an image without `uvx` it reports cannot-verify and leaves the trial unscored.

Literal
```bash
harbor run -p examples/harbor-verifier/tasks -a oracle -e docker
```
Caveat, stated up front and now observed: `harnessie verify` runs every `--check` inside an OS sandbox and fails closed without one. The image ships bubblewrap, but under Harbor's Docker backend with default confinement bubblewrap cannot create the namespaces it needs, and Harnessie reports "no OS sandbox backend on Linux; child-process execution is blocked (fail-closed policy)", exit 2, no reward file. Harbor then records the trial as errored (`RewardFileNotFoundError`). That is the harness working as specified, the diagnostic file names it, and it is why Form A exists.

With Colima, choose a jobs directory (`-o`) shared into that VM. An unreachable host bind mount can leave the verifier directory empty even when the container wrote a diagnostic.

## Testing without Harbor

From a source checkout with development dependencies, run the [verifier controls](../../tests/test_harbor_verifier_example.py). The host class test also requires Harbor. Process checks require an admitted OS sandbox.
Literal
```bash
python3 -m pytest -q -rs tests/test_harbor_verifier_example.py
```
For a shell fixture, set `HARNESSIE_VERIFY_CMD` to the path of one executable that accepts the arguments after `verify`. It must deliver current structured evidence to earn a score. This stub exits 2 without running Harnessie. The wrapper completes with an unscored diagnostic.
Literal
```bash
logs=$(mktemp -d)
printf '#!/bin/sh\nexit 2\n' > "$logs/stub"
chmod 700 "$logs/stub"
HARBOR_VERIFIER_DIR="$logs" HARNESSIE_VERIFY_CMD="$logs/stub" bash examples/harbor-verifier/tasks/calc-add-mean/tests/test.sh
cat "$logs/harnessie-verify.json"
```
## Evidence and limits

The [D01 controls](../../audits/d01-consumers-2026-12-12.md) cover local reuse, mixed outcomes and delivery failures. The digest-pinned task image was built on December 21, 2026 on arm64 with Colima, using uv 0.13.4. In a plain container, after the oracle solution, `tests/test.sh` downloaded no installer, installed harnessie 1.5.1 with the image's `uvx` and ended cannot-verify: both checks were blocked for lack of a sandbox backend and no reward file was written. That is the same outcome the October run recorded for this form. The image was not built for amd64 and the task was not rerun under Harbor, so the [October acceptance](../../audits/harbor-verifier-acceptance-2026-10-05.md) is still the only Harbor evidence and covers the earlier image. A later digest or uv update needs its own build. The portable pytest comparison has a separate [Node reader](../compare-pytest/interpret.mjs). Never interpret its result as a legacy verify event log. Neither example authenticates hostile code or grants permission to merge.

The [October Docker trials](../../audits/harbor-verifier-acceptance-2026-10-05.md) describe the earlier example. The host form scored 1 with the oracle agent, 0 with the no-op agent and stayed unscored with an empty check list. The in-sandbox form failed closed. Those trials do not qualify the revised example on Docker.
