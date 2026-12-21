# HardGuard25 identifier alignment, 2026-12-21

Scope: `harness/ids.py` only, for [issue 60](https://github.com/snapsynapse/harnessie/issues/60). This is a dated record of local observations on macOS. It is not a full HardGuard25 conformance claim and it authorizes no identifier migration.

## Upstream identity

- Repository: https://github.com/snapsynapse/hardguard25, public and archived on GitHub when read on December 21, 2026.
- Tag `v1.4.0`, tag object `e76b3d2d4b116d5f245f255a5cdb313913aeb4ce`, commit `b442b887a7d91369581e84b9dc04eb60a44cbc4f`. GitHub reported the tag signature as verified. The local copy resolved to the same tag object and commit.
- Reference implementation: `python/hardguard25/__init__.py`, SHA-256 `cac238a26dff724f370af1809a4135669e8b42b31ec56865b808a40a8c20ad7f`, MIT.
- Shared vectors: `conformance/vectors.json`, SHA-256 `38aaa26a643e28df8b302ea7373847c9eecfc0f44f452ab2408f83b214be8b7b`, CC BY 4.0. A byte copy lives in `tests/fixtures/hardguard25-1.4.0/` with both upstream license files and a `provenance.json`.

## Earlier vendored revision

The module entered Harnessie on July 6, 2026 in commit `b6667a5` with no recorded upstream revision. It was a condensed adaptation, so no upstream file matches it byte for byte. Its string constants (separator pattern and both error messages) match upstream commits `d7cb047` (1.3.2) and `e6549c9` (1.3.3) and no later revision. `e6549c9` was the upstream head on the vendoring date. That brackets the origin. It does not prove it.

## Inventory

Producers, all through `generate(5, check_digit=True)`:

| Call site | Identifier | Where it is stored or shown |
|---|---|---|
| `harness/state.py` `new_run_id` | `YYYYMMDD-HHMMSS-` plus six characters | run directory name, events, reports, CLI arguments |
| `harness/adversarial.py` | `DR-` plus six characters | `ref` in decision record frontmatter |
| `harness/tools/builtin.py` `request_change` | `CR-` plus six characters | `change_request` event and the tool result text |

Parsers: none. No module in `harness/`, `examples/` or `scripts/` imports `normalize`, `validate`, `check_digit` or `verify_check_digit`. Only tests call them. The AIDR exporter checks `DR-` references with its own pattern and does not use this module.

Consequence: the earlier input-echoing error messages had no runtime caller and no log path inside Harnessie. They remained reachable by any code that imports `harness.ids`.

## Result against the 1.4.0 shared vectors

`tests/test_ids_conformance.py` reads every group in the vector file and fails if a future fixture adds a group no test reads.

Before the change, 13 shared-vector cases failed:

- 4 `normalize_rejection` cases. Python's `\s` also removes U+001C to U+001F, so those inputs were accepted.
- 3 `non_ascii_rejection` cases. `str.upper()` expands U+FB00 to `FF`, which is inside the alphabet.
- 6 `rejection_messages` cases, three inputs through `normalize` and `check_digit`. Messages echoed the input or omitted the code point.

Four further cases outside the shared vectors also failed: `generate` accepted `True` as a length and raised `TypeError` for other non-integers.

After the change all 156 cases in that file pass, as do the existing identifier, adversarial and ownership tests. The full local results are in the pull request that carries this record.

## What changed

- `normalize` removes only hyphen, underscore, dot and the pinned Unicode White_Space set. It folds only ASCII a to z, rejects empty and separator-only input, and names the first offending code point as `U+XXXX`.
- `check_digit` folds only ASCII, reduces modulo 25 at each step, and reports the code point without chaining the lookup error.
- `verify_check_digit` requires a payload and a check character after normalization.
- `generate` refuses a length that is not a positive integer with `ValueError`.

Generation and checksum arithmetic give the same output as before for every valid payload. No stored run identifier, decision reference or change-request reference changes or needs rewriting.

Compatibility: a caller that relied on the old permissive parsing now gets a refusal for inputs containing U+001C to U+001F, non-ASCII letters that uppercase into the alphabet, or other non-ASCII characters. Error message text changed. Harnessie itself has no such caller.

## Limits

- Evidence is the shared vector file plus the deterministic generator tests the specification asks for. The upstream cross-runtime verifier and its independent oracle were not run here.
- The module is an adaptation, not a byte copy, of the upstream file. Equality with upstream is behavioral and only as far as these tests reach.
- Linux was not exercised locally. Hosted CI covers it.
- Upstream is archived. Harnessie maintains `harness/ids.py` in this repository from here on. A future change to the module must keep the 1.4.0 vectors passing or record why it departs from them.
