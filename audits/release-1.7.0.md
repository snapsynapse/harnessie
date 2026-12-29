# Harnessie 1.7.0 release evidence

[PR #82](https://github.com/snapsynapse/harnessie/pull/82) merged at `881720eb5c7a99dff1021e1cd947dfe78d403301`. [Main CI](https://github.com/snapsynapse/harnessie/actions/runs/52195604495) passed on that commit. The signed annotated `v1.7.0` tag object `eaecd2ff75d489c94dff77eae169b50c6109428d` resolves to the same commit, and a clean checkout verified its SSH signature.

## Distribution

- The [GitHub release](https://github.com/snapsynapse/harnessie/releases/tag/v1.7.0) published on December 29, 2026 UTC. The [tagged workflow](https://github.com/snapsynapse/harnessie/actions/runs/52450937067) built and attached the wheel, sdist, CycloneDX SBOM and checksum file. [Independent verification](release-1.7.0/github-provenance.json) matched all four files and their attestations to the tagged workflow.
- The locked macOS gate passed 2,765 tests with 4 skips, 27 expected failures and 85 of 85 offline evals. All three native run-record confinement cases passed on macOS Seatbelt and in the Linux bubblewrap job. The fresh-wheel run and resume observation smoke passed.
- The protected [PyPI deployment](https://pypi.org/project/harnessie/1.7.0/) passed after Sam approved it. [Both PyPI files](release-1.7.0/pypi-integrity.json) matched the GitHub digests and passed Trusted Publisher attestation verification. A [fresh Python 3.12.16 install](release-1.7.0/pypi-consumer.json) loaded the published wheel, passed dependency checks, and passed both evals in a newly scaffolded project. See the [workflow job record](release-1.7.0/release-jobs.json).
- The deployed assistant guide and sidecar matched the signed tag. Both [Google DNS](release-1.7.0/dns-google.txt) and [Cloudflare DNS](release-1.7.0/dns-cloudflare.txt) returned the same 1.7.0 guide digest. [Hosted GuideCheck](release-1.7.0/guidecheck-prepublication.json) reached Level 3 under profile 2.0.0, with zero blockers and four warnings. The verifier reported `anchor.hosted.unverified`. The [dated live Siteline scan](release-1.7.0/siteline-live.json) scored 100/100 using the local CLI after the public endpoint retired.

## Downstream distribution and limits

At core publication, Verify Action v0.2.5 and Homebrew still distributed core 1.6.0. Their 1.7.0 updates follow separate release checks. Engine wrappers retain their separate release train. The remaining manual accessibility review stays on the roadmap under its existing deferral.

The Verify Action 0.2.6 candidate pins core 1.7.0. All [nine offline fixture cases](release-1.7.0/verify-action-local.txt) passed using the composite shell steps in a clean local snapshot with macOS Seatbelt and the mock provider. Hosted Linux CI and publication are pending.

The Homebrew candidate uses the attested 1.7.0 PyPI source archive. A sandboxed source install in a disposable arm64 macOS prefix passed formula style and tests, strict audit, linkage, installed version and dependency checks. The 1.7.0 formula checks the guided offline baseline, which replaced the earlier readiness message. This test used copied preinstalled build dependencies. The normal Homebrew prefix and published tap were outside this test.
