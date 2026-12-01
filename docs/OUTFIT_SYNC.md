# Automatic outfit updates in the owned game

This extends the creator-installed local visual in [OWNED_GAME_APPEARANCE.md](OWNED_GAME_APPEARANCE.md). It does not add appearance modification to other creators' games.

**Verified in normal Roblox Player on 1 December 2026:** version 40 is published. Three automatic changes—an alternative without wings, the original account look, and restoration of the selected winged outfit—rendered in the same live Stage 17 session through the running simulation proxy's equip endpoint. No game rejoin or further publication was needed.

The proxy saves the active account's selected avatar to `diagnostics/local-inventory.json`. `owned_outfit_sync.py` watches its canonical outfit fingerprint, waits for changes to settle, and uploads a complete validated description through normal authenticated Roblox Studio APIs. A background Studio process is used for each changed selection. It exits after an uncached read confirms that exact revision. No account avatar is saved and no purchase is submitted.

The dedicated Roblox data store is `LocalOutfitSync_v1`, with one owner-specific key. The watcher neither reads nor writes checkpoint, currency, inventory, or other gameplay stores. Existing Studio API access was verified before use; no access settings were changed and no Open Cloud API key or external web server is required. Studio must remain installed and signed in to the configured owning account.

The upgraded server polls the outfit key every five seconds while the owner is present. It builds a new appearance source with Roblox's avatar APIs and publishes the source only after construction. The local renderer reads that source's description and replaces its previous visual after validating the new source. It checks actual accessories and a manifest of render nodes, sizes, meshes, and textures; cached description metadata alone does not prove complete replication. Server-only cache descendants are excluded from the completeness requirement. A changed fingerprint triggers an update without respawning or republishing. The gameplay character remains responsible for movement, collisions, and camera control.

Uploads take time to start Studio, verify ownership, and confirm storage; asset loading adds further delay. An editor selection is not an instantaneous game update. Invalid metadata, a different active account, unavailable assets, a failed upload, or an incompatible rig do not establish a working new outfit. The last working visual remains where validation can preserve it.

## Join readiness and watcher recovery

Version **51** adds an immediate uncached selection read when the owner joins, instead of waiting for the first five-second poll. The client preloads the selected visual assets. An owner-only `ReplicatedFirst` loading screen stays over the first game view until the complete outfit is attached and ready. It has a continue button after eight seconds and a 45-second timeout, so a failed asset cannot trap the player behind the cover. This follows Roblox's documented [custom loading screen](https://create.roblox.com/docs/players/loading-screens) approach.

The native fixture verified that the cover released with the selected fingerprint and content-ready state, followed by two outfit changes and two player generations. The fresh live Player test separately verified the current 17-item black outfit with white wings. Its join-cover release marker followed the renderer-ready marker by 73 milliseconds. This verifies event ordering and the resulting visible outfit; no first-frame video measurement or zero network delay is claimed.

The uploader still needs time to store a newly equipped selection. A selection that is still uploading is not yet available to the game. The join cover prevents revealing an incomplete loaded outfit; it cannot predict a future upload. The five-second polling loop remains for changes while playing.

During publication the watcher was intentionally stopped. An automatic approval-review usage limit blocked its restart, leaving an older stored outfit even after the local editor changed. After native access became available, the watcher was restarted, the latest exact selection was uploaded and verified, and a fresh live game join showed that selection. The proxy and watcher were left running. Recovery and join evidence is in `diagnostics/owned-game-sync/join-readiness/live-result.json` and `live-current-outfit.png`.

## Installation and operation

`prepare_outfit_sync_install.py` prepares a guarded upgrade of the two previously reviewed scripts. It verifies the exact place, universe, creator, signed-in Studio account, and existing script/module sources. Changed or unknown sources are preserved. If the staged replacement fails partway, it restores the previous sources. It never publishes by itself.

The latest upgrade is installed and published as version 51. Native macOS automation permission is working, and live dynamic updates have passed. Subsequent outfit changes require no manual Studio editing or publishing.

`diagnostics/owned-game-sync/settings.json` enables automatic watcher startup alongside inventory/purchase simulation. Start the normal workflow with:

```bash
./start_currency_edit.sh --simulate-inventory --simulate-purchases
```

Equip a supported outfit in the local editor and keep the proxy running while playing the owned experience in Roblox Player. Later selections sync automatically. The watcher can also be started explicitly:

```bash
.venv/bin/python -u owned_outfit_sync.py
```

`--once` uploads and confirms the current selection once. The normal stop helper includes the watcher. Its own native upload process is cleaned up if interrupted.

Progress is recorded in `diagnostics/owned-game-sync/status.json`. `stored` means Roblox storage confirmed the exact selected fingerprint and revision; it does not independently prove rendering. Native logs and generated configuration remain private local diagnostics. No credentials are included in the concise status file.

## Validation

The first native upload was confirmed through an uncached read. An isolated native Player test changed the full outfit to a second look, changed it back, and tested two player-character generations. All assertions passed with zero failures, including rejection of a source with an actual accessory removed. The server independently confirmed the local visual did not replicate and original server-side visibility remained unchanged. The separate live published-game test visually verified an 18-item selected look, a 17-item alternative, a 10-item original account look, and restoration of the selected look. All three changes stayed in the same session and caused new renderer-ready events. Live toggle and respawn were not part of this acceptance session; their coverage comes from the isolated fixture.

The Python regression suite passes **273 tests, with 18 unavailable-fixture skips**. New tests cover account isolation, incomplete selections, exact upload receipts, guarded dedicated-store writes, failed-upload status, and repeated selection changes including returning to the first outfit.

Private receipts are under `diagnostics/owned-game-sync/`, including `live-sync-result.json`, `publication-result.json`, `live-verified-*.png`, `readiness.json`, the per-upload `runs/` directories, and `replication-tests-v2/replication-test-results.json`.

This verifies compatible R15 looks in the owned experience. Every catalog item and rig combination is not verified. Unavailable assets and incompatible rigs can block a change. Animations mirror the gameplay character; arbitrary selected animation packs and emotes are not automatically substituted.
