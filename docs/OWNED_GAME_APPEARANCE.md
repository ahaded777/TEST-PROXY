# Local appearance in the owned experience

**Version 64 is published in Sky Rush Obby, 1 December 2026.** The owner-only visual now supports validated accessory position, rotation, and scale adjustments and coalesces repeated in-flight builds. A persistent uploader avoids restarting Studio for every equip. Two real proxy equips became ready in normal Player in 2.940 and 2.107 seconds in the same session, and the current outfit was restored. See [OUTFIT_SYNC.md](OUTFIT_SYNC.md) for operation, evidence, and limits. This is not a guarantee for every asset or instantaneous loading.

The user explicitly authorized publishing the creator scripts. Public experience metadata and an authenticated Studio check confirmed ownership. The installer checked the target place, universe, signed-in Studio account, and existing script sources. This solution applies to that owned experience; the universal proxy path for other creators' games remains unresolved.

An earlier fresh live test verified a 17-item black outfit with white wings after restarting a stopped sync watcher. The loading cover cleared after the renderer-ready event. See `diagnostics/owned-game-sync/join-readiness/live-result.json`. The earlier three-change test below remains historical evidence; the current selection is the user’s newer outfit.

## Implementation

- `owned_outfit_sync.py` and `owned_outfit_worker.py` watch the active account's simulated selection and upload a validated description to the dedicated `LocalOutfitSync_v1` store through a persistent authenticated background Studio helper. It confirms the exact revision with an uncached read. The normal launcher starts the configured watcher automatically.
- `studio/LocalAvatarSelection.luau` validates descriptions, colors, supported properties, accessories, ownership, and selection revisions.
- `studio/LocalAvatarSource.server.luau` polls the dedicated selection key while the owner is present and creates an engine-built appearance source in ReplicatedStorage. It strips scripts from generated models and includes a render-node manifest.
- `studio/LocalAvatarVisual.luau` validates actual accessories and render nodes before cloning the source locally. It hides the original locally, follows its root, and mirrors animations. The original character retains movement, collisions, and camera control. The visual has no collision, touch, or query participation.
- `studio/LocalAvatarPreview.client.luau` applies the latest complete source on spawn or selection change and provides an **Outfit: On/Off** button. It preserves the working visual while a replacement is incomplete and cancels obsolete applications.
- `prepare_owned_game_preview.py` exports configurations, importable scripts, and isolated native test fixtures. `prepare_outfit_sync_install.py` prepares a guarded source upgrade with rollback. Neither publishes automatically.

Production adds `ServerScriptService.LocalAvatarSource` and `StarterPlayer.StarterPlayerScripts.LocalAvatarPreview`, with their data, validation, and visual modules, plus `ReplicatedFirst.LocalAvatarJoin` with its owner configuration. Fixture-only test controls are not installed in the actual experience. The sync store is separate from gameplay stores; account avatars and purchases are not saved.

## Validation and evidence

Version 30 first verified a published snapshot. An earlier automatic-update build exposed partial-model replication: cached description metadata was correct while visible accessories were missing. Version 40 waits for actual accessories and expected render nodes before replacing the visual. Server-only cache descendants are excluded from this check.

The historical version-40 live test changed the selected 18-item winged outfit to a 17-item alternative without wings, then to the account's original 10-item look, then back to the selected winged outfit. Screenshots verified each look at Stage 17 in normal Player with **Outfit: On**. All three changes passed through the running proxy's simulated equip endpoint, without sending account credentials or saving the real account avatar. The game session stayed open and no further publication was needed. The selected original outfit is restored.

The latest isolated native fixture passed two player-character generations, two outfit changes, and all three accessory adjustment checks with zero failures. It checks actual accessories, rejects an intentionally incomplete source, follows movement, mirrors animation, checks noncollision, and restores visibility when disabled. The server independently confirms the visual and visibility changes remain local. Live toggle and respawn were not exercised in the final live acceptance session; their coverage comes from the isolated fixture.

The Python regression suite completed with **281 tests, OK, 18 skipped** for unavailable recorded fixtures.

Private evidence under `diagnostics/owned-game-sync/`:

| File | Meaning |
| --- | --- |
| `publication-result.json` | Version-40 publication and actual editor source checks. |
| `live-sync-result.json` | Three live automatic changes in the same Player session. |
| `live-verified-original.png` | Selected winged outfit before changes. |
| `live-verified-alternative.png` | Alternate full look without wings. |
| `live-verified-baseline.png` | Original account look. |
| `live-verified-restored.png` | Selected winged outfit restored after both alternatives. |
| `replication-tests-v2/replication-test-results.json` | Native lifecycle, update, completeness, and server-isolation checks. |
| `status.json` | Uploader progress; storage confirmation alone is not visual verification. |

Historical snapshot evidence remains under `diagnostics/owned-game-preview/`.

## Scope and limits

- Production applies the visual only to the configured owner. Other players retain the server's appearance.
- The live test covers compatible R15 looks. Incompatible rigs, unavailable assets, or incomplete metadata can prevent a change; every catalog item and rig combination is not verified.
- Animations mirror the gameplay character. Arbitrary selected animation packs and emotes are not automatically substituted.
- Keep the simulation proxy and watcher running for new selections. Upload, polling, and asset loading introduce delay. Studio must remain installed and signed in for the background uploader, but changing an outfit requires no manual Studio editing or publishing.
- The arbitrary-game proxy path remains unresolved. This creator-installed success does not establish UDP outfit replacement.

To revert the published behavior, remove the two production scripts and the join-cover script, then publish the reverted experience. New servers then use the original appearance behavior.
