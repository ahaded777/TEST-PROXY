# XMODZ local Roblox proxy

This is a Windows development project for observing selected traffic from a local Roblox Player, maintaining account-scoped avatar preview state, and experimenting with local appearance rendering. It is a collection of scripts, not a finished portable application.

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
9. [Desktop user guide](docs/USER_GUIDE.md): local UI features and simulation boundaries.
10. [Feature compatibility](docs/COMPATIBILITY.md): actual evidence and limitations by feature.
11. [Release notes](docs/RELEASE_NOTES.md): current development snapshot.

## Current status

Documentation snapshot: **1 December 2026**. The latest workspace unittest run discovered 195 tests: 0 failures, 0 errors, and 21 skipped in 8.591 seconds through `run_tests.ps1`, which resolved the local decoder source paths. The separate supported Studio NPC matrix passed 34/34 cases. These are distinct from live proxy body rendering, which remains disabled and unverified. See the [feature compatibility matrix](docs/COMPATIBILITY.md) and [body workflow report](docs/BODY_PREVIEW_WORKFLOW.md) for coverage and limitations.

The workspace now includes a first local desktop application (`xmodz_desktop.py`) and launcher (`start_xmodz.ps1`). It provides local profile views, cached catalog browsing, purchase simulation, avatar model edits, an optional cached local headshot preview, model-only JSON import/export, local outfits, emote slots, a guarded Roblox Studio NPC preview export, settings, and filtered diagnostics. It is a development-stage application: animation playback, complete avatar rendering, clean-machine packaging, and live appearance compatibility are not complete.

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

Read [SHARING.md](docs/SHARING.md) before copying this folder. `diagnostics`, `captures`, and `decoded_responses` can contain private traffic, account data, and session keys. Decoder sources are separate research dependencies and need their own provenance and license review; do not package them blindly.

## Custom Robux Display

The desktop app now has a dedicated **Custom Robux Display** page with Enable, amount, Apply, Reset, and response status controls. See [usage and integration boundaries](docs/CUSTOM_ROBUX_DISPLAY.md). This edits only supported local read-only balance responses; it does not grant real Robux.

## Local item purchases

Marketplace now opens an XMODZ item viewer with a blue price button, thumbnail confirmation, Buy Now/Cancel, progress, persistent local transaction, and Equip Now. See [the local purchase workflow](docs/LOCAL_PURCHASE_WORKFLOW.md). This interface is independent of the official Roblox purchase button and never submits a real purchase or Roblox ownership confirmation.

