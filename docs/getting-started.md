# Getting started with Harnessie

This is the path from install to a first real run: install, prove the harness works offline, point it at a model, run a real job, and read the record it leaves behind. The full reference is [the user guide](GUIDE.md).

New to this? You are welcome here. A harness is the structure you put around an AI model so it can do real work while you stay in control: it sets what the AI may do, checks the work before moving on, and writes down what happened. Harnessie is built to be a safe first one; the [threat model](threat-model.md) lists each safety property beside the code and the test that enforce it. Installation reaches the package index, but the offline verification commands and guided mock run call no AI provider. Provider access begins only when you configure and opt into it. If you have never used a terminal or cloned a repository, start with the gentler [quickstart](quickstart.md), which assumes no git or shell fluency and includes a glossary and a Windows/WSL2 page.

In more technical terms: Harnessie is a brain-agnostic multi-agent harness. An orchestrator decomposes a goal into task packets, cheap workers execute them inside a jailed workspace, and an independent verifier gates every phase before the next one starts. The structure carries the quality floor; the model carries the ceiling. You swap models by editing one YAML file.

## 1. Install

Requires Python 3.11 or newer. PyYAML and jsonschema install automatically; the model adapters are standard-library, so no vendor SDK is needed.

```bash
pip install harnessie          # or: pipx install / uv tool install
harnessie init my-project      # scaffold + guided readiness check + zero-dollar mock run
cd my-project
```

`harnessie init` prints (recorded on macOS with 1.5.1; your Python version and sandbox line may differ):

```text
initialized Harnessie project at .../my-project
wrote 9 file(s)

Guided first run — is this machine ready?

  [ok  ] Python: Python 3.15 meets the 3.11+ requirement.
  [ok  ] Sandbox: OS sandbox backend detected: seatbelt. Shell work will be confined.
  [ok  ] API keys: No API key needed: this scaffold uses the mock brain, so your first run costs zero dollars. To use a real brain later, edit config/models.yaml and export its key as an environment variable (never store a key in the file).
  [ok  ] First run: Zero-dollar mock run: 2/2 eval baseline checks passed. Your harness works end to end and billed nothing.

You are ready. Run your first workflow:
  harnessie run workflows/build-and-verify.yaml --goal "your goal here"
Then read what happened in plain language:
  harnessie report <run_id>
```

The suggested workflow stops at `plan` because the scaffold uses a mock model. In the project directory, run `harnessie eval evals/baseline.yaml` to inspect the two offline checks. The [quickstart](quickstart.md#step-3-check-the-mock-project) shows both paths. Post-1.6.0 source recommends the offline checks directly. This page continues in a source checkout with a real model.

PyPI distributes [Harnessie 1.6.0](../audits/release-1.6.0.md). For the experimental [pytest comparison](../examples/compare-pytest/README.md), select a trusted project interpreter with pytest installed using `--python`. Homebrew and Verify Action v0.2.5 distribute core 1.6.0; the evidence is in [the release record](../audits/release-1.6.0.md#downstream-distribution). An in-place Homebrew upgrade in the default prefix remains untested.

Working on Harnessie itself (or wanting the test suite)? Install from source instead:

```bash
git clone https://github.com/snapsynapse/harnessie.git
cd harnessie
pip install -e ".[dev]"
```

## 2. Prove it works offline

The test suite and the eval scorecard both run against a deterministic mock brain with no network. Run them first; if they pass, the harness's own tests and evals pass on your machine before any API key is involved.

```bash
python3 -m pytest -q            # unit + integration suite, mock brain
python3 -m harness.cli eval     # deterministic eval scorecard
python3 -m harness.cli verify-manifest
```

You should see the suite pass and the eval print one `PASS` line per scenario. On 2026-11-25, at the 1.5.1 source, the summary lines read as below; counts change as tests are added.

```text
2319 passed, 4 skipped, 28 xfailed
eval scorecard: 76/76 passed
trust manifest OK: 21 file(s)
```

Nothing here calls a provider or touches the network.

## 3. Point it at a brain

Models live in `config/models.yaml` as named tiers. Out of the box the `frontier`, `mid`, and `cheap` tiers are Anthropic models and read their key from an environment variable; the `local` tier is any OpenAI-compatible endpoint (Ollama, vLLM, llama.cpp, and similar).

Pick one. To use the Anthropic tiers, run the command below. After it starts, the shell waits silently: paste the API key, which is not shown, and press Return. Reading it this way keeps the key out of shell history.

Literal
```bash
read -rs ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY
```

Or run entirely local by leaving the key unset and routing task classes at the `local` tier in `config/models.yaml` (it already points at `http://localhost:11434/v1`). You never put a key in the file; the file names the environment variable, the harness reads it at run time.

To smoke-test real providers before a workflow, opt in explicitly:
```bash
HARNESSIE_LIVE=1 \
HARNESSIE_OPENAI_COMPAT_BASE_URL=http://localhost:11434/v1 \
python3 -m harness.cli eval --live
```
Without the flag and provider configuration, live rows are shown as skipped.

## 4. Run a workflow

The simplest built-in workflow plans a code change, implements it, and gates it on tests plus an independent verifier.

```bash
python3 -m harness.cli run workflows/build-and-verify.yaml \
  --goal "a CLI todo app with tests"
```

Every run gets an id. The command prints it, and the run's artifacts land under `runs/<run_id>/`. The output depends on the model, so there's no fixed transcript here: it streams one line per event, then ends with a summary naming each phase's status and the one action to take, in the shape the [quickstart](quickstart.md#step-4-read-what-happened) shows.

The built-in worker is a declared `phase_type`, so its first exact contract is a maiden voyage. Harnessie runs and verifies it in the ignored `.maiden/` runtime directory without changing `workspace/`, then reports `needs_approval`. Inspect the staged path named in the report, run `harnessie approve-maiden <run_id> implement`, and resume with the same workflow and goal. Later runs of that unchanged contract write normally.

For a worked, data-backed example (assessing a policy against a list of obligations, with a verifier that catches fabricated citations) see [examples/policy-compliance/README.md](../examples/policy-compliance/README.md).

## 5. Read the evidence

A run never just says "done". It leaves a journal, a hash-chained event log, and proof artifacts. Two commands read them back:

```bash
python3 -m harness.cli report <run_id>   # phases, results, proofs
python3 -m harness.cli audit  <run_id>   # verify the hash chain + governance timeline
```

`report` shows what each phase did and where its proofs are. `audit` re-verifies the event log link by link (exit 0 clean, exit 1 if a linked earlier event was edited, removed, or reordered; an edited final event or a truncated tail still verifies unless you kept the final digest elsewhere) and renders one composite timeline of agent and operator actions: consents, ownership claims and denials, structured refusals, gate verdicts, and any decision records.

## 6. When a run stops

Silence is never success. Every run ends in a named stop condition, and each maps to one operator action. The common ones:

- `complete`: the goal was met and every gate passed. Nothing to do.
- `needs_human`: a gate failed after the retry ladder was exhausted. Read the proofs under `runs/<id>/proofs/`, fix the task or the acceptance criteria, and re-run.
- `needs_approval`: a new phase contract produced verified staged output. Inspect the `.maiden/` path named in the report, run the reported `approve-maiden` command, then resume.
- `needs_arbitration`: a contested decision produced dissent. Open `runs/<id>/decisions/DR-<phase>.md`, record your decision in it, and re-run.
- `budget` or `max_steps`: the run hit a ceiling. Raise it in `config/models.yaml` or the phase, or narrow the goal.

Resume with `harnessie resume <run_id> <workflow> --goal "..."`. It re-runs only the phases that did not pass. The full table is in [the user guide](GUIDE.md#when-a-run-halts).

## 7. Start your own project

To scaffold a fresh project layout (config, workflows, agents, ownership) rather than working inside this repo:

```bash
harnessie init my-project
```

## Where to next

- [User guide](GUIDE.md): the complete guide, concepts to extension.
- [ARCHITECTURE.md](../ARCHITECTURE.md): why the harness is shaped this way, with the source-to-decision map.
- [GOVERNANCE.md](../GOVERNANCE.md): consent, ownership, contested decisions, and the audit model.
- [SECURITY.md](../SECURITY.md): the prompt-injection and secret-handling model, and the sandbox backends.
