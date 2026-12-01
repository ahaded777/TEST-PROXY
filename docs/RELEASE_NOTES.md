# Release notes

## Workspace development snapshot — 1 December 2026

- Fixed a Windows inventory persistence race by serializing same-process writes, using unique temporary files, retrying transient file replacement locks, and cleaning failed temp files.
- Purchase simulation now rolls back in-memory state and returns a clear local-save failure if persistence fails.
- Added modular local application services for cached catalog search, read-only public item details, explicitly local purchase simulation, avatar edits, outfit snapshots, emote slot assignments, verified relay status, and Studio preview-place export.
- Added the first full XMODZ desktop shell with dashboard, Avatar Studio, Marketplace, Inventory, Outfits, Animations, Settings, and filtered Logs & Diagnostics pages.
- Added a PowerShell desktop launcher, dynamic Roblox Player discovery with an override, saved Player path configuration in Settings, user guide, compatibility matrix, and staged audit notes.
- Added `run_tests.ps1` to select the project Python environment and resolve the external decoder source paths automatically or through `-DecoderRoot` / `XMODZ_DECODER_ROOT`.
- Added an opt-in Settings control for the limited cached local headshot renderer; it clearly states that this only affects the intercepted client image.
- Added neck accessory rendering to local headshots when a matching captured head attachment exists; unmatched neck placements are skipped without discarding the portrait.
- Latest full suite: 195 tests, 0 failures, 0 errors, 21 capture-dependent skips. Hidden Tk smoke built all eight desktop pages; relay status rejects stale PID and mismatched process identities. Added guards for unknown prices and missing observed profiles, plus model-only avatar configuration import/export and R6/R15 Studio export checks.

This is a development snapshot, not a packaged or production release. Native GUI appearance, a clean-machine installation, portable packaging, full avatar rendering, and live proxy body behavior remain unverified or incomplete.
