# XmodzProxy local integration — 1 December 2026

The Windows workspace is integrated with `https://github.com/xmodzclean/XmodzProxy.git`, upstream commit `78e3617`. The local code was preserved as its own commit and merged with upstream history on branch `merge/local-xmodz`. Nothing was pushed to GitHub.

## Preserved local behavior

- Tk desktop, local item viewer, public catalog/bundle link loading and confirmation UI.
- Persistent local spending wallet, atomic transactions, duplicate protection and shared process locks.
- Configurable read-only Robux display and optional linked-wallet source.
- Original response comparison evidence, authenticated-account guards and safe reset behavior.
- Windows Player discovery, installation overrides, hidden helper launch, and stop controls.
- Shared diagnostics path overrides and packaged-build state migration.
- Existing Studio NPC preview resources and HTML templates.

## Integrated upstream changes

Portable/macOS launch and stop tools, Mach-O inspection, XML avatar-model parsing, standalone-head handling, clothing preview support, stronger game-session classification, incomplete-appearance guards, expanded cart metadata matching, and owned-game synchronization tooling were retained. Experimental features retain their existing opt-in controls; the merge did not start publishers, Studio uploads, purchases, or new game interception sessions.

Conflict resolution kept local balance/price validation and rollback rather than reverting to upstream's older unlimited preview inventory. The portable launcher now preserves saved balance settings when no explicit balance is supplied. Cart results can match collectible product identifiers while the local spending checks remain active. A project-local signed-15-bit quaternion decoder resolves a mismatch with the separately supplied research decoder version.

## Verification

The untouched upstream checkout ran **281 tests** in this Windows environment and reported **2 failures, 8 errors, 23 skips**. The failures included platform-specific signal/path assumptions, absent local fixtures/Studio resources, and the research decoder mismatch. This baseline was checked before integration.

The merged review checkout ran **379 tests: OK, 28 skipped, no failures or errors**. The combined suite includes the local real-Tk purchase workflow, linked-wallet 90-price deduction, persistence and concurrency checks alongside upstream regressions. Python compilation and Git whitespace/conflict checks passed. macOS-only signal tests and unavailable symlink capabilities are explicitly skipped on this Windows host; capture/resource-dependent checks state their requirements.

This does not verify live macOS behavior, a published owned experience, every avatar combination, or native-client purchases. Live macOS/owned-game statements elsewhere in upstream documentation describe upstream's historical evidence.

## Missing upstream resources

The supplied Git repository references but does not track these required optional Studio sources:

- `studio/LocalAvatarSource.server.luau`
- `studio/LocalAvatarPreview.client.luau`
- `studio/LocalAvatarVisual.luau`
- `studio/LocalAvatarSelection.luau`
- `studio/LocalAvatarJoin.client.luau`
- `studio/LocalAvatarVisualTest.server.luau`
- `studio/LocalAvatarVisualTest.client.luau`
- `studio/CLIReport.luau`

The optional `studio/AvatarGraphSnapshot.luau` source is also absent. The existing local NPC exporter works without that optional module. Complete owned-game packaging reports its missing sources explicitly, its source-dependent packaging test is skipped, and automatic owned-game synchronization is disabled when the required sources are missing. These missing components were not fabricated or replaced with dummy scripts.

## Backup and local data

Original source backup: `C:\Users\abdoi\Desktop\XmodzProxy-local-backup-20261201-a01f4dcd`. Its `source-manifest.json` records file hashes. Integration and test evidence is under `C:\Users\abdoi\Desktop\XmodzProxy-merge-review\.merge-audit`.

The original workspace's diagnostics, balances, inventory, purchase history, TLS keys, captures, logs, and installed dependencies are not source replacements. They remain local and are excluded by the repository allow-list. HTML and Studio source resources are explicitly tracked, while runtime/private directories remain ignored.

Restart XMODZ and its relay when ready to load the merged code. Existing processes were not restarted as part of this merge.
