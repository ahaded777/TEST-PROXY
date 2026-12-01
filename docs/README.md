# XMODZ local Roblox proxy

This is a macOS/Windows development project for observing selected traffic from a local Roblox Player, maintaining account-scoped avatar preview state, and experimenting with local appearance rendering. It is a collection of scripts, not a finished portable application.

**On macOS, start with [MACOS.md](MACOS.md).** It records the current port, commands, verification, and remaining limitations.

The main relay is `session_currency_proxy.py`. The older `roblox_proxy.py` uses a different interception design; do not treat their commands or certificate requirements as interchangeable.

**For a single-file handoff, send [PROJECT_GUIDE.md](PROJECT_GUIDE.md).** It combines the complete guide below and works without sending this workspace or any private diagnostics.

**Local simulation does not grant Robux, items, badges, subscriptions, or server-side avatar ownership.** A local success response is not proof that Roblox accepted a purchase or saved an outfit. To equip legitimately owned items for normal server replication, use Roblox's normal accepted equipment/save flow before joining an experience. An experience can still use its own character rules.

## Read in this order

1. [Setup and commands](SETUP.md): dependencies, machine-specific paths, modes, and shutdown.
2. [How the system works](ARCHITECTURE.md): HTTP/TLS, avatar state, rendering, and game traffic.
3. [Configuration and route reference](CONFIGURATION.md): startup dialog, images, notices, themes, headshots, and matched endpoints.
4. [Avatar coverage and limitations](AVATAR_SUPPORT.md): body parts, clothing, accessories, animation, and spawn timing.
5. [Troubleshooting](TROUBLESHOOTING.md): connection failures, lingering interception, lag, and stale previews.
6. [Sharing with a friend](SHARING.md): what to send, what to keep private, and portability gaps.
7. [Development and testing](DEVELOPMENT.md): source map, verification, and remaining work.
8. [Body preview integration](BODY_PREVIEW_WORKFLOW.md): Korblox, R6/R15 candidates, supported Studio results, and the live-testing approval boundary.

## Current status

Documentation snapshot: **30 November 2026**. The historical Windows regression run passed **167 tests**; the current Mac regression run completed with **203 tests, OK, 18 skipped** for missing recorded fixtures. The separate supported Studio NPC matrix passed **34/34 cases**. These are distinct from live proxy body rendering, which remains disabled and unverified. See the body workflow report for coverage and limitations.

| Area | Current evidence |
| --- | --- |
| Editor/profile avatar response consistency | Tests preserve selected asset IDs, rig, scales, and RGB colors across supported response shapes. |
| Local outfits and inventory | Account-scoped snapshots, category filtering, bundle/Look expansion, and HTTP mock handling have regression coverage. |
| In-game accessories and emotes | Selected examples were observed in collaborative tests; the receive-side implementation remains experimental. |
| Complete bodies and dynamic heads in games | Complete local replacement is not implemented. Accessory success does not establish body support. |
| Body preview development | Offline R15 rigid/R6 CharacterMesh candidates integrated; supported Studio Korblox comparison and native R6/R15 cases passed. No experimental body packets sent to Player. |
| Local headshots | A limited neutral head/accessory renderer exists; it is not Roblox's complete official renderer. |
| Seamless first visible spawn | Not implemented or measured as achieved. |
| Respawning and arbitrary game switching | Universal correctness has not been verified. |

This documentation is a design/setup snapshot, not a live runtime status page. A separate launch request can enable the proxy. Saved PID/status files can be stale; inspect live processes before treating them as current state.

## Important before sharing

Read [SHARING.md](SHARING.md) before copying this folder. `diagnostics`, `captures`, and `decoded_responses` can contain private traffic, account data, and session keys. Some required decoder source code is also stored under `diagnostics`, so simply deleting or including that whole directory is not a correct packaging strategy.

