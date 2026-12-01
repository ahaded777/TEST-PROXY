# XMODZ technical audit

Audit started 1 December 2026 against the existing workspace. This is a staged audit; it does not certify live Roblox behavior or a clean-machine installation.

## Current baseline

- The project contains the current TLS/HTTP relay, a separate legacy proxy, account-scoped local inventory, outfit snapshots, avatar response projections, mesh readers, offline body planning, a Studio NPC harness, and 35 `test_*.py` modules.
- The original `robux_avatar_preview.py` remains a small test menu. A new `xmodz_desktop.py` now provides the first multi-page desktop application, backed by `xmodz_services.py`.
- The full unittest discovery now finds 195 tests. `run_tests.ps1` resolves the decoder source paths, then the latest run completed with 0 failures, 0 errors, and 21 skipped tests in 8.591 seconds. The skips are capture/fixture dependent.
- Plain unittest discovery without those paths produced 10 import errors. The source trees are available under a separate local `New folder/udp-research` directory; that is a workstation-specific test input, not a path suitable for distribution. The wrapper also accepts `-DecoderRoot` or `XMODZ_DECODER_ROOT` when relocated.
- The desktop Settings page now exposes the opt-in cached local headshot renderer. It remains a client-side thumbnail substitution and does not update the Roblox account image.
- The limited headshot scene now includes neck accessories when their captured attachment matches the head anchor; unsupported neck placements are skipped so they do not erase the rest of the portrait.
- Added shared data-root resolution to the session relay, local avatar caches, Studio fixture exporter, offline appearance builder, preparation watcher, and experimental game-skin relay. Source-tree mode retains `project/diagnostics`; a packaged build will use `%LOCALAPPDATA%\XMODZ\diagnostics` with an allowlisted non-destructive state copy.
- This workspace has no Git metadata or version history available through the installed shell. Preserve a separate backup before larger refactors.

## Findings by priority

### P0 — Local purchase persistence could fail during overlapping saves — fixed, pending restart

`LocalInventory.save()` used one shared `.tmp` filename. Concurrent calls could collide on Windows; the relay log recorded `PermissionError` while replacing `local-inventory.json`, and the purchase response fell through as a generic failure. Saves now use unique temporary files, a per-path thread lock, a bounded retry for transient replace locks, and cleanup. Purchase simulation catches persistence `OSError`, restores in-memory state, and returns a clear local-save failure response. Regression tests cover concurrent saves and rollback after a forced save error.

The active purchase-simulation path still blocks the original purchase request. Local success is only a local simulation and cannot buy an item or change Roblox ownership.

### P1 - Desktop application is at its first functional local stage

The new `xmodz_desktop.py` provides a dashboard with verified relay identity status, Avatar Studio, Marketplace, Inventory, Outfits, Animations, Settings, and filtered Logs & Diagnostics pages. Avatar Studio can export a guarded `.rbxlx` place for the existing official `HumanoidDescription` NPC harness. Its service layer uses local inventory/outfit state and labels simulated purchases and avatar edits. An automated hidden Tk smoke test built all eight pages; interactive visual layout has not been reviewed; animation playback, full-avatar rendering, full-workspace import/export, and portable packaging remain incomplete. The generated Studio place passes structural and guard checks; its native visual run is still unverified.

### P1 - Setup is more repeatable, but distribution is not ready

Operational launchers now discover Roblox and Fishstrap Player installs dynamically, with a Settings page override persisted under `%LOCALAPPDATA%\XMODZ\settings.json` and the `XMODZ_ROBLOX_PLAYER` environment override. Exploratory binary-analysis utilities retain workstation-specific paths and are not part of normal startup.

### P1 - Asset browsing is improved but remains metadata-limited

The desktop app searches cached metadata and can fetch read-only public catalog details by item ID. It does not yet provide paginated marketplace discovery or robust coverage for every item family. Catalog reads remain separate from local purchase simulation.

### P2 — Avatar rendering remains intentionally limited

The local headshot renderer handles captured heads and selected head accessories, not the clothes/body framing in the requested profile image. Body and layered-clothing preview coverage also remains incomplete. The Studio NPC workflow is useful for supported descriptions, but does not prove Player proxy compatibility.

### P2 — Several tests require private captures

The current suite skips capture-dependent tests when inputs are unavailable. At least one shared-data test previously errored if its optional local packet was absent; it now skips with a clear reason. Keep private captures out of distributable packages and create sanitized fixtures for portable coverage.

## Next implementation sequence

1. Review the desktop app interactively on Windows and refine layout, keyboard use, and accessibility from actual use.
2. Provide a documented, configurable decoder-source setup and a portable source-only test command without bundling private captures.
3. Remove or parameterize remaining workstation paths in exploratory analysis tools; operational launchers now auto-discover the Player.
4. Expand catalog discovery and item-family compatibility while retaining clear unsupported states.
5. Extend rendering only where captured inputs support it; retain explicit unsupported states for clothing, body rigs, and native widget refresh.
6. Package only reviewed source and sanitized fixtures, never the account state or private capture directories.

## Scope not yet verified

No clean-machine install, interactive visual review, packaged executable, full native Roblox lifecycle test, universal R6/R15 rendering, or complete local marketplace workflow has been verified in this audit stage. See [COMPATIBILITY.md](COMPATIBILITY.md) for per-feature evidence.
