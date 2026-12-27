# Harnessie 1.6.0 release evidence

[PR #64](https://github.com/snapsynapse/harnessie/pull/64) landed at `6c782a7deca7b513eab349bc70c8b4cf13753512`. [Merged CI](https://github.com/snapsynapse/harnessie/actions/runs/49075130754) passed. The signed annotated [tag](https://github.com/snapsynapse/harnessie/tree/v1.6.0) object `b18d8f461525cfbdbc1611578ee2557d90ff2302` identifies that commit. Publication took place on December 12 in Denver, December 13 UTC.

## Distribution

- [GitHub release](https://github.com/snapsynapse/harnessie/releases/tag/v1.6.0) at 06:15 UTC. The [tagged workflow](https://github.com/snapsynapse/harnessie/actions/runs/49075712248) recorded 2,425 passing tests, 35 skips, 28 expected failures and 76 passing offline evaluations. The [job record](release-1.6.0/release-jobs.json) distinguishes completed jobs from skipped recovery jobs.
- [Original build verification](release-1.6.0/github-provenance.json) covers the wheel, source archive, CycloneDX inventory and checksums. The protected [PyPI deployment](https://pypi.org/project/harnessie/1.6.0/) completed at 06:29 UTC. Both [distributions and publisher attestations](release-1.6.0/pypi-integrity.json) matched the release workflow. An [isolated Python 3.12.16 consumer](release-1.6.0/pypi-consumer.json) installed the same wheel digest from the public index and passed dependency checks.
- The [hosted guide check](release-1.6.0/guidecheck-postpublication.json) at 06:33 UTC reached Level 3 under profile 2.0.0 with zero blockers and three warnings. The 8,154-byte guide matched the sidecar, DNS and repository hashes. The verifier reported no qualifying independent anchor. The earlier Level 4 result covers different bytes.

## Downstream distribution

- Verify Action v0.2.5 was published December 24, 2026 UTC. Both v0.2.5 and stable `v0` resolve to `598ce695050967a791937059c955aaff75ef1da1`, with a default core version of 1.6.0. All nine offline fixture jobs passed with a mock provider. [Action release](https://github.com/snapsynapse/harnessie-verify-action/releases/tag/v0.2.5) · [Fixture jobs](https://github.com/snapsynapse/harnessie-verify-action/actions/runs/51496753345)
- Homebrew PR #9 merged December 24, 2026 UTC at `c9d0646d6d23a0f07c5b718227d99c9fb4ae789d`. The formula change at `e7a3e076df217619ecb116f0d7b32782895a1109` uses the 1.6.0 PyPI source and isolates Python dependencies. The PR records passing style, strict audit, formula tests, dependency checks, and installed CLI checks in an isolated arm64 macOS prefix. A separate in-place upgrade from 1.5.1 to 1.6.0 ran in the default arm64 macOS prefix on December 24 UTC. Formula testing, strict audit, linkage, dependency consistency, and CLI smoke checks passed. A December 27 readback matched the installed 1.6.0 receipt to tap merge `c9d0646d6d23a0f07c5b718227d99c9fb4ae789d` and confirmed that the installed CLI uses the 1.6.0 keg. [Homebrew PR #9](https://github.com/snapsynapse/homebrew-tap/pull/9)

## Remaining limits

The [comparison](../examples/compare-pytest/README.md) is experimental. [Synthetic first runs](compare-first-run-2026-12-12.md) and [consumer checks](d01-consumers-2026-12-12.md) do not establish developer adoption, recipient understanding or browser accessibility. An initial macOS matrix stopped at a combined input-integrity, redaction and exit-consistency assertion after six cases. Diagnostic repeats and a full rerun passed. The individual failing condition remains unknown.

The separate engine wrappers remain at 0.1.0. A successful [PR job](https://github.com/snapsynapse/harnessie/actions/runs/49074533817) skipped the verifier step when configuration was absent.
