# Automatic outfit updates in the owned game

Version **64** is published in Sky Rush Obby. The owner-only appearance source now preserves supported accessory position, rotation, and scale adjustments, and coalesces repeated requests for an outfit that is already being built. The normal launcher uses a persistent authenticated Studio uploader instead of starting Studio separately for every equip.

Two changes through the real local simulation proxy completed in the same normal Roblox Player session and used the same Studio helper:

| Test look | Equip to confirmed write | Write to renderer ready | Equip to renderer ready |
| --- | ---: | ---: | ---: |
| Accessory position/rotation/scale and body-width change | 2.276 s | 0.664 s | 2.940 s |
| Restore the current selected outfit | 1.497 s | 0.610 s | 2.107 s |

These are measured examples with loaded assets, not a bound for other outfits or a claim of instant loading. The original selected outfit was restored. An earlier attempt began after Player had already returned to Home; its failed receipt is retained separately and is not counted as an appearance failure or success.

## Operation

```bash
./start_currency_edit.sh --simulate-inventory --simulate-purchases
```

Equip a supported outfit in the local editor, then play the owned experience in normal Roblox. Keep the proxy and watcher running. No manual Studio editing or publication is needed for later outfit changes. Studio must remain installed and signed in to the configured owning account. The first helper startup still takes time; subsequent changes reuse it.

`owned_outfit_sync.py` starts the persistent watcher by default. `--once` performs one separately verified upload. `--legacy-worker` retains the earlier process-per-change uploader. The normal stop helper allows the persistent watcher enough time to finish a write, close its child, and restore its temporary Studio setting.

The helper uses normal localhost HTTP in its unpublished Studio data model; the installed Studio streaming API was unavailable. It restores the previous HTTP setting on orderly shutdown. Stop the watcher before editing or publishing that game in Studio, so this temporary setting is restored first. A native startup/shutdown test confirmed restoration. The worker waits rather than reopening a detected owned editor session repeatedly.

## Data flow and boundaries

1. The simulation proxy saves the active account's selected model in `diagnostics/local-inventory.json`.
2. The watcher validates the owning account and the full supported description, and waits 0.25 seconds for changes to settle. Rapid changes coalesce into the latest pending selection.
3. `owned_outfit_worker.py` serves descriptions only on `127.0.0.1`, behind a disposable token, an exact Host check, bounded receipts, and data-only routes. It neither accepts arbitrary Lua nor exposes a network-wide listener. Tokens and native logs stay in private diagnostics.
4. One guarded Studio process receives selections, writes only the dedicated `LocalOutfitSync_v1` owner key, and confirms the exact fingerprint and monotonic revision with an uncached read. Its receipt separately records write completion and verification times. A stale in-flight receipt cannot discard a newer pending look.
5. The published server reads immediately on join and polls once per second while the owner is present and read budget is available. It builds an engine appearance source, strips scripts, and publishes a render-node manifest. Duplicate requests for the same build are coalesced.
6. The local renderer waits for actual accessories and render nodes, validates supported adjustment metadata, preloads visual assets, and attaches the visual. The original character retains gameplay movement, collisions, and camera control. Other players retain the server appearance.

No account avatar or purchase is saved. No Open Cloud key or public web host is required. Gameplay stores are not read or written. The helper uses the existing authenticated Studio APIs for the configured owned experience.

`diagnostics/owned-game-sync/status.json` has a periodic heartbeat and reports the current worker mode. `stored` proves an exact storage receipt; it does not independently prove rendering. Native client-ready events and screenshots supply separate live evidence.

## Join loading and remaining limits

The owner-only `ReplicatedFirst` cover waits until a complete outfit is attached and its assets are ready. It provides a continue action after eight seconds and a 45-second timeout. See Roblox's [loading-screen documentation](https://create.roblox.com/docs/players/loading-screens). The server polling loop leaves read budget in reserve through the documented [budget API](https://create.roblox.com/docs/reference/engine/classes/DataStoreService).

A selection still uploading is not yet available to the game. The cover cannot predict a future upload. Studio startup, network requests, storage, model construction, replication, and asset loading remain asynchronous. The two live timings above do not establish a first-frame video guarantee.

The verified cases are compatible R15 outfits in the owned game. Every catalog item, unavailable asset, body/rig combination, makeup type, and future Roblox feature is not verified. Incompatible rigs and unsupported metadata remain explicit failures rather than silently claiming a complete outfit. Animation tracks still mirror the gameplay character; arbitrary selected animation packs and emotes are not substituted. Other creators' games remain outside this creator-installed implementation.

## Validation

The regression suite passes **281 tests, 18 skipped** for unavailable recorded fixtures. Bridge tests cover selection coalescing, return to a previous look, exact dispatched receipts, stale receipts, invalid accounts, malformed acknowledgements, duplicate receipts, and shutdown wakeup. Adjustment tests preserve coordinate axes and reject malformed vectors.

An isolated native Player fixture passed two outfit changes and two character generations, checked all three accessory adjustments, rejected incomplete accessory replication, and verified walking, animations, noncollision, visibility restoration, and server isolation. A separate native bridge test rejected unauthenticated and wrong-Host requests, reused one Studio process for two exact writes, and confirmed HTTP-setting restoration. Its second write committed in 0.455 seconds; that storage measurement is separate from the live full-path timings above.

Private evidence under `diagnostics/owned-game-sync/`:

| Artifact | Meaning |
| --- | --- |
| `coverage/publication-result.json` | Version-64 source publication. |
| `coverage/player-tests/test-results.json` | Native lifecycle and accessory-adjustment fixture. |
| `persistent/native-reuse-test.json` | Same-process writes, localhost access checks, and settings restoration. |
| `persistent/shutdown-test.json` | Normal watcher shutdown and settings restoration. |
| `persistent/live-result.json` | Two exact live changes and measured write/render times. |
| `persistent/live-restored-current-outfit.png` | Final restored appearance in normal Player. |
| `persistent/live-initial-inactive-test.json` | Earlier inactive-session test, retained for diagnosis. |

Historical version-40 automatic-update evidence, version-51 join readiness, and version-56 polling-only checks remain in their existing diagnostic directories.
