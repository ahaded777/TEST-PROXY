# XMODZ local Roblox proxy

**Lobby-to-game investigation, 2 December 2026:** the selected outfit is persisted locally, but simulation blocks the real avatar save. A fresh public API comparison confirms that the current local and platform appearances differ. The existing desktop now includes a read-only comparison and manual Roblox avatar handoff; it does not implement universal private outfits in third-party games. See [the findings, implementation, and test procedure](docs/LOBBY_TO_GAME_HANDOFF.md).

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

**Version 64 is published in the owned game.** The launcher now reuses one authenticated Studio uploader for later equips, and the creator scripts preserve supported accessory position, rotation, and scale adjustments. Two changes through the real local proxy became ready in normal Roblox Player in **2.940 s** and **2.107 s**, in the same game session and with the same helper. The current outfit was restored. See [automatic outfit sync](docs/OUTFIT_SYNC.md) and [owned-game appearance](docs/OWNED_GAME_APPEARANCE.md).

Documentation snapshot: **1 December 2026**. The regression suite passes **281 tests, OK, 18 skipped**. Native fixtures verify lifecycle, adjustment metadata, animation, toggling, incomplete replication, and server isolation; live timing evidence is separate. Every item/rig combination and instant loading are not guaranteed. Arbitrary-game proxy rendering remains unresolved.

Start `./start_currency_edit.sh --simulate-inventory --simulate-purchases` and keep it running. Studio must remain installed and signed in, but no manual Studio changes or publication are needed per outfit. The first helper startup takes time; later changes reuse it. Stop the watcher before editing/publishing the owned game in Studio so its temporary HTTP setting can be restored.

| Area | Current evidence |
| --- | --- |
| Editor/profile avatar response consistency | Tests preserve selected asset IDs, rig, scales, and RGB colors across supported response shapes. |
| Local outfits and inventory | Account-scoped snapshots, category filtering, bundle/Look expansion, and HTTP mock handling have regression coverage. |
| macOS native launch and capture | Player stays open through the UDP relay and joins a game; a genuine `rbx-rtcio` handshake was captured. Game application keys were absent, so the packet-based appearance path remains blocked. A separate HTTP resource preview visibly changed the selected classic shirt; full outfits remain incomplete. |
| In-game accessories and emotes | Selected examples were observed in collaborative tests; the receive-side implementation remains experimental. |
| Mac classic clothing resource preview | Selected scorpion shirt visibly verified in one native game session. Shared image substitution does not create accessories or replace body/head instances. |
| Creator-installed local outfits | Version 64 adds validated accessory adjustments and duplicate-build coalescing. The persistent uploader and two live R15 changes passed. Other catalog/rig combinations are not all verified. |
| Universal bodies and dynamic heads in games | Complete arbitrary-game proxy replacement is not implemented. Creator-installed success does not establish universal support. |
| Body preview development | Offline R15 rigid/R6 CharacterMesh candidates integrated; supported Studio Korblox comparison and native R6/R15 cases passed. No experimental body packets sent to Player. |
| Local headshots | A limited neutral head/accessory renderer exists; it is not Roblox's complete official renderer. |
| Join appearance readiness | Version 51 preloads the owner’s outfit behind a loading cover. Native tests verify the selected fingerprint at release; a live join verifies readiness event order and the resulting outfit. Zero network delay and first-frame video timing are not established. |
| Respawning and arbitrary game switching | Universal correctness has not been verified. |

This documentation is a design/setup snapshot, not a live runtime status page. A separate launch request can enable the proxy. Saved PID/status files can be stale; inspect live processes before treating them as current state.

## Important before sharing

Read [SHARING.md](docs/SHARING.md) before copying this folder. `diagnostics`, `captures`, and `decoded_responses` can contain private traffic, account data, and session keys. Some required decoder source code is also stored under `diagnostics`, so simply deleting or including that whole directory is not a correct packaging strategy.


## Windows desktop and local purchase integration

The merged Windows app starts with `start_xmodz.ps1`. The local desktop, persistent spending wallet, atomic local item transactions, and configurable read-only balance display are retained. See [the desktop guide](docs/USER_GUIDE.md), [local purchases](docs/LOCAL_PURCHASE_WORKFLOW.md), and [Custom Robux Display](docs/CUSTOM_ROBUX_DISPLAY.md).

For the repository's native local purchase/avatar simulation on Windows, use `start_local_preview.ps1` or **Settings → Start local preview**. This enables purchase blocking and the local inventory, then links the spending wallet after current-session authentication. `start_currency_edit.ps1` without simulation flags only changes the balance display.

Upstream live macOS/owned-game statements above are historical upstream evidence, not verification of this Windows merge. See [the merge report](docs/MERGE_REPORT.md) for the checks performed here and missing external resources.
