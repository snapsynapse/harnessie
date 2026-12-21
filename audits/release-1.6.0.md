# Harnessie 1.6.0 release evidence

[PR #64](https://github.com/snapsynapse/harnessie/pull/64) landed at `6c782a7deca7b513eab349bc70c8b4cf13753512`. [Merged CI](https://github.com/snapsynapse/harnessie/actions/runs/49075130754) passed. The signed annotated [tag](https://github.com/snapsynapse/harnessie/tree/v1.6.0) object `b18d8f461525cfbdbc1611578ee2557d90ff2302` identifies that commit. Publication took place on December 12 in Denver, December 13 UTC.

## Distribution

- [GitHub release](https://github.com/snapsynapse/harnessie/releases/tag/v1.6.0) at 06:15 UTC. The [tagged workflow](https://github.com/snapsynapse/harnessie/actions/runs/49075712248) recorded 2,425 passing tests, 35 skips, 28 expected failures and 76 passing offline evaluations. The [job record](release-1.6.0/release-jobs.json) distinguishes completed jobs from skipped recovery jobs.
- [Original build verification](release-1.6.0/github-provenance.json) covers the wheel, source archive, CycloneDX inventory and checksums. The protected [PyPI deployment](https://pypi.org/project/harnessie/1.6.0/) completed at 06:29 UTC. Both [distributions and publisher attestations](release-1.6.0/pypi-integrity.json) matched the release workflow. An [isolated Python 3.12.16 consumer](release-1.6.0/pypi-consumer.json) installed the same wheel digest from the public index and passed dependency checks.
- The [hosted guide check](release-1.6.0/guidecheck-postpublication.json) at 06:33 UTC reached Level 3 under profile 2.0.0 with zero blockers and three warnings. The 8,154-byte guide matched the sidecar, DNS and repository hashes. The verifier reported no qualifying independent anchor. The earlier Level 4 result covers different bytes.

## Remaining limits

The [comparison](../examples/compare-pytest/README.md) is experimental. [Synthetic first runs](compare-first-run-2026-12-12.md) and [consumer checks](d01-consumers-2026-12-12.md) do not establish developer adoption, recipient understanding or browser accessibility. An initial macOS matrix stopped at a combined input-integrity, redaction and exit-consistency assertion after six cases. Diagnostic repeats and a full rerun passed. The individual failing condition remains unknown.

Homebrew 1.5.1 and Verify Action v0.2.4 still use [core 1.5.1](release-1.5.1.md#downstream-acceptance). The separate engine wrappers remain at 0.1.0. A successful [PR job](https://github.com/snapsynapse/harnessie/actions/runs/49074533817) skipped the verifier step when configuration was absent.
