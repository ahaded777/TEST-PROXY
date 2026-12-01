# XMODZ local Roblox proxy

This is a macOS/Windows development project for observing selected traffic from a local Roblox Player, maintaining account-scoped avatar preview state, and experimenting with local appearance rendering. It is a collection of scripts, not a finished portable application.

**On macOS, start with [MACOS.md](docs/MACOS.md).** It covers setup, launch/check/stop commands, the portable watcher and capture path, native Mach-O inspection, and remaining Windows-specific research tools. `./start_currency_edit.sh --check` checks prerequisites without starting anything.

The main relay is `session_currency_proxy.py`. The older `roblox_proxy.py` uses a different interception design; do not treat their commands or certificate requirements as interchangeable.

**For a single-file handoff, send [PROJECT_GUIDE.md](PROJECT_GUIDE.md).** It combines the complete guide below and works without sending this workspace or any private diagnostics.

**Local simulation does not grant Robux, items, badges, subscriptions, or server-side avatar ownership.** A local success response is not proof that Roblox accepted a purchase or saved an outfit. To equip legitimately owned items for normal server replication, use Roblox's normal accepted equipment/save flow before joining an experience. An experience can still use its own character rules.

## Read in this order

1. [Setup and commands](docs/SETUP.md): dependencies, machine-specific paths, modes, and shutdown.
2. [How the system works](docs/ARCHITECTURE.md): HTTP/TLS, avatar state, rendering, and game traffic.
3. [Configuration and route reference](docs/CONFIGURATION.md): startup dialog, images, notices, themes, headshots, and matched endpoints.
4. [Avatar coverage and limitations](docs/AVATAR_SUPPORT.md): body parts, clothing, accessories, animation, and spawn timing.
5. [Troubleshooting](docs/TROUBLESHOOTING.md): connection failures, lingering interception, lag, and stale previews.
6. [Sharing with a friend](docs/SHARING.md): what to send, what to keep private, and portability gaps.
7. [Development and testing](docs/DEVELOPMENT.md): source map, verification, and remaining work.
8. [Body preview integration](docs/BODY_PREVIEW_WORKFLOW.md): Korblox, R6/R15 candidates, supported Studio results, and the live-testing approval boundary.

## Current status

**Automatic outfit updates now work locally in normal Roblox Player in the owned game.** Version 40 is published, and three later selection changes were visibly verified in the same Stage 17 session without rejoining or republishing. The original winged outfit was restored for that test; the user has since selected a newer look. Version 51 adds an immediate stored-selection read and a loading cover with asset preloading. A fresh live join verified the latest 17-item black outfit with white wings after the sync watcher was restored. See [automatic outfit sync](docs/OUTFIT_SYNC.md) and [owned-game appearance](docs/OWNED_GAME_APPEARANCE.md). Arbitrary-game proxy rendering remains unresolved.

Documentation snapshot: **1 December 2026**. The latest Mac regression suite completed with **273 tests, OK, 18 skipped** for unavailable fixtures. Native fixtures cover lifecycle, animation, toggling, incomplete replication, and outfit changes; live Player screenshots separately verify three automatic changes. Live toggle and respawn checks remain unverified. See the [appearance investigation](docs/APPEARANCE_INVESTIGATION.md) for the distinction between creator-installed rendering and the unresolved game-connection proxy path.

Start `./start_currency_edit.sh --simulate-inventory --simulate-purchases` and keep it running for automatic updates in the owned experience. The enabled watcher uploads supported selected outfits through a background Studio helper; no manual Studio changes or publication are needed per outfit. Allow time for upload, server polling, and asset loading. Studio must remain installed and signed in.

| Area | Current evidence |
| --- | --- |
| Editor/profile avatar response consistency | Tests preserve selected asset IDs, rig, scales, and RGB colors across supported response shapes. |
| Local outfits and inventory | Account-scoped snapshots, category filtering, bundle/Look expansion, and HTTP mock handling have regression coverage. |
| macOS native launch and capture | Player stays open through the UDP relay and joins a game; a genuine `rbx-rtcio` handshake was captured. Game application keys were absent, so the packet-based appearance path remains blocked. A separate HTTP resource preview visibly changed the selected classic shirt; full outfits remain incomplete. |
| In-game accessories and emotes | Selected examples were observed in collaborative tests; the receive-side implementation remains experimental. |
| Mac classic clothing resource preview | Selected scorpion shirt visibly verified in one native game session. Shared image substitution does not create accessories or replace body/head instances. |
| Creator-installed local outfits | Version 40 visibly updates compatible selected R15 looks for the owner in the owned game. Actual accessories and render nodes are checked before replacement. Other catalog/rig combinations are not all verified. |
| Universal bodies and dynamic heads in games | Complete arbitrary-game proxy replacement is not implemented. Creator-installed success does not establish universal support. |
| Body preview development | Offline R15 rigid/R6 CharacterMesh candidates integrated; supported Studio Korblox comparison and native R6/R15 cases passed. No experimental body packets sent to Player. |
| Local headshots | A limited neutral head/accessory renderer exists; it is not Roblox's complete official renderer. |
| Join appearance readiness | Version 51 preloads the owner’s outfit behind a loading cover. Native tests verify the selected fingerprint at release; a live join verifies readiness event order and the resulting outfit. Zero network delay and first-frame video timing are not established. |
| Respawning and arbitrary game switching | Universal correctness has not been verified. |

This documentation is a design/setup snapshot, not a live runtime status page. A separate launch request can enable the proxy. Saved PID/status files can be stale; inspect live processes before treating them as current state.

## Important before sharing

Read [SHARING.md](docs/SHARING.md) before copying this folder. `diagnostics`, `captures`, and `decoded_responses` can contain private traffic, account data, and session keys. Some required decoder source code is also stored under `diagnostics`, so simply deleting or including that whole directory is not a correct packaging strategy.

