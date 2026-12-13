# Harnessie 1.6.0

Would this test have caught the original bug? The experimental `harnessie compare` command runs a selected pytest example against a Git baseline and a proposed change. Start with the [Café example](examples/compare-pytest/README.md). Its [readable receipt](examples/compare-pytest/receipt.md) and [JSON result](examples/compare-pytest/valid.json) show the same assertion failing twice on the original and passing twice on the change. A separate formatting test passed on both versions.

## What changed

- Choose a working change or a committed candidate. Harnessie checks the selected test source, observed imports and assertion execution in fresh copies. Use additional guards for behavior that must keep working.
- Compare commands across two prepared directories when a Git comparison is unsuitable. These results describe command outcomes. They cannot establish why a command failed.
- Review the receipt before sharing it. Keep private logs, commands and paths local. An invocation ID pairs the two views. It cannot authenticate a sender. Independent Node and POSIX examples show how to check the result and delivery.
- Keep the 0, 1 and 2 exit contract. Only a complete success can pass. The [Harbor verifier example](examples/harbor-verifier/README.md) clears old rewards and requires complete evidence to score. A confirmed rejection still blocks CI when another check or proof delivery fails, and Harbor leaves that trial unscored.

## Compatibility and limits

The named pytest mode targets small, trusted pure-Python projects with direct imports, explicit test nodes and macOS Seatbelt or Linux bubblewrap. Choose a trusted interpreter with pytest installed. Existing 1.x authoring schemas and the plugin contract are unchanged. The comparison JSON is experimental. Review the expected producer, caller request, nonce, process exit and delivered receipt together before accepting a new version.

The [first-run evidence](audits/compare-first-run-2026-12-12.md) and [consumer controls](audits/d01-consumers-2026-12-12.md) use synthetic cases. Pytest 8.0.0 lacks the native warning-limit behavior used in the qualification checks. No real-project pilot, user comprehension result or browser accessibility acceptance is claimed. A passing example establishes only what ran for that input.

## Delivery status

See the [publication record](audits/release-1.6.0.md) for GitHub and PyPI artifacts, attestation checks and the hosted Level 3 guide receipt. Homebrew 1.5.1 and Verify Action v0.2.4 use core 1.5.1. Engine wrappers remain independent at 0.1.0.
