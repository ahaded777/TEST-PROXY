# XMODZ local Roblox proxy: complete project guide

Documentation snapshot: **30 November 2026**. This standalone file explains the current development project, its setup, architecture, configuration, tested behavior, and remaining limitations. You can send this file alone to a friend; it contains no captured account data or session secrets.

The main relay is `session_currency_proxy.py`; the older `roblox_proxy.py` is a different implementation. Local simulation does not grant real Robux, ownership, subscriptions, or server-side equipment. Complete in-game body replacement and seamless first-visible spawning remain incomplete.

The historical Windows automated run passed **167 tests**. A separate supported Studio NPC matrix passed **34/34 cases**. Neither proves live proxy body rendering or clean-install compatibility. See the body-stage update at the end for the new workflow and its limits.

## macOS port update

The current macOS workflow uses Python 3.12 and `requirements-mac.txt`. Run `./setup_mac.sh`, then `./start_currency_edit.sh --check`. To inspect a launch configuration without changing processes, use `./start_currency_edit.sh --observe-avatar --capture-game-udp --dry-run`. Remove `--dry-run` to start observation and restart the selected installed Player. `./stop_currency_edit.sh` stops this workspace's relay and watcher with bounded waits; reopen Player normally afterward.

The Mac regression run completed with **183 tests, OK, 18 skipped** for unavailable recorded fixtures. The HTTP launcher, direct/wrapped QUIC capture, portable watcher, symlinked state paths, and native Mach-O static inspection have local verification. The installed ARM64 binary, body resources, and headshot UI resources were inspected read-only. Live Mac game appearance, respawns, and first-visible rendering remain unverified. Game preparation needs matching normally emitted session keys; Windows process-memory acquisition was not ported. Body transmission remains offline. The original Windows instructions and Studio evidence below are historical and do not establish Mac runtime compatibility.

## Contents

- [Setup and commands](#setup-and-commands)
- [How the project works](#how-the-project-works)
- [Configuration and matched routes](#configuration-and-matched-routes)
- [Avatar coverage and known limitations](#avatar-coverage-and-known-limitations)
- [Troubleshooting and returning to normal Roblox](#troubleshooting-and-returning-to-normal-roblox)
- [Sharing this project with a friend](#sharing-this-project-with-a-friend)
- [Development, testing, and evidence](#development-testing-and-evidence)
- [Body preview integration update](#body-preview-integration-update)

## Setup and commands

These instructions describe the current scripts. They do not claim that an untested friend's PC will work without changes. Read [the sharing checklist](#sharing-this-project-with-a-friend) first.

### Platform and dependencies

The observed environment is Windows with PowerShell 5.1 and Python **3.12.10**. The main interception path uses mitmproxy's Windows local redirector and its driver. Python's standard library alone is insufficient.

The dependency files currently cover only part of the project:

| File or component | Dependencies |
| --- | --- |
| `requirements.txt` | `mitmproxy>=10.0` |
| `requirements-headshots.txt` | NumPy, Pillow, `DracoPy==2.2.0` |
| Current game transport/decoder path | Also needs `aioquic` and `zstandard`. |
| Process/soak monitoring | `psutil`. |
| Optional binary-inspection utilities | Some use `capstone` and `pefile`; these are not needed merely to read the documentation. |

Versions present when the local regression suite passed:

```text
mitmproxy 11.1.3             mitmproxy-windows 0.11.5
cryptography 44.0.3         h11 0.14.0
hpack 4.1.0                aioquic 1.2.0
zstandard 0.23.0           numpy 2.3.5
Pillow 12.0.0              DracoPy 2.2.0
psutil 7.0.0
```

This is an environment snapshot, not a complete lockfile. In particular, the project imports mitmproxy internals, so the broad `>=10.0` requirement does not establish compatibility with every later release.

Example installation in a separate environment, after obtaining the required source dependencies:

```powershell
Set-Location -LiteralPath 'C:\Projects\XmodzProxy'
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-headshots.txt
python -m pip install aioquic==1.2.0 zstandard==0.23.0 psutil==7.0.0
```

Replace the example folder with the actual location. Activation is subject to the PC's existing PowerShell policy; do not change security policy just to copy these commands. The launch scripts resolve `python` from the current environment.

### Paths that must be adapted

Several launchers hardcode this workstation's player directory:

```text
C:\Users\User\AppData\Local\Fishstrap\Versions\version-2c6fd5e09aaf4cfa
```

Inspect `$versionDir` in:

- `start_currency_edit.ps1`
- `launch_keylog_test.ps1`
- `start_purchase_capture.ps1`
- `start_cosmetic_preview_player.ps1`

Also review the version-specific `PLAYER` constant in `roblox_webview_processes.py` if using the embedded-browser preview. It must identify the intended installed Player before its WebView descendants can be selected.

On another PC, use that PC's actual installed `RobloxPlayerBeta.exe` directory. A Roblox update can change the directory and protocol behavior. No automatic version compatibility guarantee exists.

Two research source trees are expected at these relative locations:

```text
diagnostics/udp-research/modern-decoder/src/
diagnostics/udp-research/decoder/python/
```

The first provides imports such as `core.state` and `packets.value_decoder`; the second provides `rbxraknet`. They are not replaced by installing the two root requirements files. Preserve source provenance and license obligations; do not copy their private session-key files or entire working directories. See [SHARING.md](#sharing-this-project-with-a-friend).

### Choose a mode deliberately

Run commands from the project directory. PowerShell uses `Set-Location`; CMD's `cd /d` syntax is not valid here.

#### Normal Roblox, without this project's interception

After completing the stop checks below, launch the actual installed executable directly:

```powershell
$playerPath = 'C:\Path\To\Installed\RobloxPlayerBeta.exe'
Start-Process -FilePath $playerPath -ArgumentList '--app'
```

This is different from `launch_keylog_test.ps1`, which adds session-key logging and can add embedded-browser diagnostic flags.

#### Observe the real avatar flow

```powershell
.\start_currency_edit.ps1 -ObserveAvatar -CaptureGameUdp
```

This launcher restarts the selected Player and starts a relay that observes real avatar responses. It does not enable local purchase/inventory or in-game appearance editing. Game capture is bounded but still produces private diagnostic data. Do not combine `-ObserveAvatar` with simulation switches.

#### Currency display preview

```powershell
.\start_currency_edit.ps1 -Balance 1337
```

This enables the local response editor. It changes a supported currency display response, not the server balance. It does not by itself enable the full simulated inventory.

#### Local inventory and purchase simulation

```powershell
.\start_currency_edit.ps1 -SimulateInventory
```

In the Python entry point, inventory simulation also enables purchase simulation and editing. Recognized purchase mutations are blocked and answered locally. This is a testing mode, not a way to buy or own items. Unknown routes are not guaranteed to be simulated; do not treat this mode as a blanket protection against real purchases.

#### Experimental in-game appearance path

```powershell
.\start_currency_edit.ps1 -LocalGameSkins
```

This switch enables game capture, avatar asset capture, simulated inventory, and the automatic appearance watcher. See [coverage limitations](#avatar-coverage-and-known-limitations) before using it. Full body replacement is not implemented, and connection stability is not guaranteed.

#### Genuine purchase capture

`start_purchase_capture.ps1` is an observation tool: it forwards genuine purchase traffic and records responses. It does **not** fake purchases or protect against real charges. Do not use it as a safe purchase-simulation launcher.

`start_cosmetic_preview_player.ps1` is a specialized existing-relay launcher. It expects the relay to be running, the Player to be closed, and a non-elevated PowerShell host. It is not a standalone replacement for the main launcher.

### Stop and return to normal

```powershell
.\stop_currency_edit.ps1
```

The current stop script stops the known relay and watcher using PID files and command-line checks. It does **not** close every possible legacy proxy, stop Roblox, unload every driver, or undo old CA-file changes.

Close the diagnostic Player and reopen normally. Verify current processes, Windows proxy settings, and driver state using [TROUBLESHOOTING.md](#troubleshooting-and-returning-to-normal-roblox). Do not rely on a stale `.pid` file as evidence that a proxy is running.


## How the project works

### Three different kinds of state

1. **Roblox server state:** real ownership, balance, accepted avatar saves, subscriptions, and experience-authoritative character behavior.
2. **Local preview state:** this project's JSON describing simulated inventory, equipment, outfits, emotes, and cosmetic preferences.
3. **Rendered state:** what the editor, profile view, headshot widget, or running experience actually draws.

These states can disagree. For example, a local response may list a selected torso while the running game's character still contains the original torso. The project must inspect each layer separately; a successful JSON rewrite cannot prove a visible result.

### Two proxy generations

#### Legacy `roblox_proxy.py`

This script supports `player` and `system` modes. Its conventional HTTPS interception path can use a mitmproxy CA and append that certificate to Roblox installation `ssl/cacert.pem` files. System mode can set the Windows user proxy, commonly to loopback port **8877**, and attempts to restore its saved settings on orderly exit.

This path produced TLS/critical-settings failures in earlier trials. Installing a CA does not establish that the Player accepts the intercepted connection. Abrupt termination can also skip settings restoration. CA-file additions are not automatically removed by the current session-relay stop script.

#### Current `session_currency_proxy.py`

The current relay uses mitmproxy's local process redirector for `RobloxPlayerBeta`. It forwards the real server certificate and handshake and uses session secrets available to the local diagnostic session to process supported TLS 1.3 application records.

Conceptually:

```text
Roblox Player
    | local process redirection
    v
TLS record processing -> HTTP/1.1 or HTTP/2 parser
    |                         |
    |                         +-> selected local response transformations
    |                         +-> local inventory/outfit state
    v
Original Roblox server connection
```

For supported edited traffic, the relay authenticates/decrypts records, processes HTTP framing and content encoding, applies a narrow transformation, and encrypts outgoing records for that direction. It maintains separate record counters and cipher state. This is not merely replacing text in encrypted packets.

The implementation handles the three listed TLS 1.3 cipher-suite families: AES-128-GCM/SHA-256, AES-256-GCM/SHA-384, and ChaCha20-Poly1305/SHA-256. This does not establish support for all TLS versions, protocol extensions, or future clients.

`launch_keylog_test.ps1` sets `SSLKEYLOGFILE` for the launched child process. The HTTP relay consumes that local file incrementally. Game-session preparation is a separate research path and can involve session-specific process inspection; it must not be confused with the HTTP key-log mechanism. This guide does not provide an ownership or security bypass.

#### Where encryption and decryption happen

They happen on the PC running these Python helpers. The current project is not a hosted multi-user service. A friend setting an HTTP proxy address to your PC does not reproduce process redirection, local key logging, game capture, model access, or the session watcher.

Secrets are connection/session-specific, including direction-specific material. They are not one worldwide Roblox key or a reusable account-wide password. Logging out, reconnecting, or creating another connection can require new session context. Never send another person your keys as a configuration shortcut.

### HTTP response processing

The relay selects a limited set of hosts, including economy, avatar, inventory, catalog, users, thumbnail, and selected API routes as required by the active mode. It does not implement every Roblox endpoint.

Both HTTP/1.1 and HTTP/2 paths need correct message boundaries, decompression, headers, content lengths, stream completion, and cleanup. Stability work includes preserving malformed/non-JSON upstream bodies when they cannot be safely transformed, releasing completed/cancelled stream state, and dropping connection-specific parser references when TCP ends.

Local mutation handlers preserve the previous model if input is invalid or saving fails. Expected account changes during a pending request are rejected rather than applying one account's update to another.

### Avatar and inventory state

`LocalInventory` stores state in `diagnostics/local-inventory.json`. Important fields include:

| Field | Meaning |
| --- | --- |
| `activeUserId` | Identity observed from authenticated user traffic. |
| `metadata` | Learned catalog/inventory asset types, names, and bundle relationships. |
| `purchases` | Account-associated local simulated purchases. |
| `avatarBaselines` | Original observed avatar responses, kept as reference. |
| `localAvatars` | Per-account selected local avatar models. |
| `localAvatarConfigurations` | Per-account equipment configuration, including emote slots. |
| `localOutfits` | Per-account saved local outfit snapshots. |

A local equip request is validated and enriched with known metadata before persistence. In simulation mode its original server write is blocked; local success must not be described as a real server avatar save. Removing items updates the local selection; it does not revoke or grant server ownership.

`avatar_model.py` provides a common projection layer:

- Normalize RGB colors and remove stale conflicting `bodyColor3s` values when valid RGB data exists.
- Deduplicate repeated references to the same asset without duplicating equipped parts.
- Preserve rig type, scales, and the selected asset list across supported response shapes.
- Keep numeric legacy palette values separate rather than guessing a BrickColor-to-RGB conversion.

`local_outfits.py` creates synthetic local outfit IDs, stores snapshots, handles local wear/update/delete, and projects outfit inventory/details. Purchased Look data can expand bundles into their component assets. These IDs and snapshots are local; Roblox does not gain corresponding server outfits.

### Models, profile previews, and headshots

`capture_avatar_assets.py` collects supported models/resources from authorized asset traffic. It records local resource mappings and can defer work until needed files exist. Existing diagnostic files are not proof that a new account may access an asset. Authentication context used for normal asset requests is not a file to distribute.

`read_avatar_model.py` parses supported binary model representations. It is not a complete Roblox engine or a universal model loader.

Profile avatar-fetch responses can replay selected IDs, metadata, scales, colors, rig type, and supported animation mappings. Whether Roblox then renders those inputs correctly remains a separate native test.

`local_headshots.py` contains a small CPU renderer for supported neutral heads and selected head accessories. A selection fingerprint identifies cached PNG output. State saves wake its worker; generated image responses avoid HTTP cache reuse where possible. An already loaded native image widget may still retain its old image without making another request. The renderer cannot force that widget to redraw.

### Game traffic is separate from the HTTP avatar API

Recorded sessions use game datagrams, with QUIC-based transport observed in the current path. Roblox has other protocol variants; the presence of UDP alone does not identify the complete protocol.

The experimental pipeline is:

```text
bounded encrypted capture
    -> session/handshake verification
    -> authenticated transport decode
    -> application-stream extraction
    -> schema/instance/character inspection
    -> selected local accessory/emote candidate
    -> atomic plan publication
    -> receive-side relay attempt
```

`udp_capture.py` bounds each session's matching capture. Its default cap is 20,000 packets or 16 MiB of recorded hex data; reaching the cap stops collection rather than intentionally stopping forwarding. It avoids collecting unrelated datagram bodies just because they are UDP.

`auto_game_skins.py` follows new session markers for a specific Player process. `prepare_game_skin_test.py` waits for actual handshake/application/character evidence. `build_game_skin_plan.py` constructs supported records and performs structural round trips. `atomic_game_plan.py` publishes a complete plan without exposing a partly written file.

`game_skin_relay.py` attempts a session-bound receive-side transformation. It is not a server-authoritative equipment update, a body replacement engine, or evidence that other players see the result. A `sent` status means a batch was sent toward the client, not that a frame was rendered correctly.

### Other cosmetic experiments

The code also has local profile badge/header previews, theme settings, startup notice/dialog responses, and a labeled Plus information-page banner. Their settings live in small `diagnostics/local-*.json` files.

The Plus HTML preview preserves real subscription/purchase controls. Cosmetic badge state does not grant verified/staff identity, subscription eligibility, discounts, or other privileges. Startup modal rendering uses supported response shapes seen by this client, and external links may still trigger Roblox's own confirmation UI.


## Configuration and matched routes

These settings control existing local code paths. A JSON file alone does nothing unless the relevant relay/editor mode is running and the Player makes a matching request. This is a reference to this version's code, not an official or exhaustive Roblox API specification.

### Local files

All settings below are relative to the project root. Create fresh settings for another PC rather than copying account-associated diagnostic state. Missing or invalid optional setting files normally leave their corresponding cosmetic feature disabled.

| File | Purpose |
| --- | --- |
| `diagnostics/local-inventory.json` | Main persistent account-scoped selections, local outfits, metadata, simulated purchases, emotes, and themes. Do not hand-edit while the relay is writing it. |
| `diagnostics/local-headshots.json` | `enabled` switch for the limited local portrait renderer. |
| `diagnostics/local-startup-modal.json` | Native-response startup dialog enable switch, image, logo, and supported Discord button. |
| `diagnostics/local-startup-notice.json` | Notice enable switch and text. |
| `diagnostics/local-cosmetic-previews.json` | `plusPage` switch for the labeled HTML banner. |
| `diagnostics/local-profile-badges.json` | `defaults` plus per-account overrides for existing local badge/header previews. |

The repository also contains older startup-dialog experiments and helper artifacts. Their presence does not mean the current main relay is displaying a separate desktop GUI. Trace the current handler before relying on an old setting file.

### Startup dialog

Example using the project's current public banner/logo references, initially disabled:

```json
{
  "enabled": false,
  "discordUrl": "https://discord.gg/xmodzproject",
  "imageAsset": "rbxassetid://74244362169745",
  "logoAsset": "rbxassetid://89277263256746"
}
```

`startup_modal_preview` in `local_inventory.py` matches a GET for `/modals-api/v1/modal` with `entryPoint=HomepageLaunch`, and only replaces an empty successful modal response. It preserves an actual server-provided modal and errors.

The title/body and button labels are currently defined in that function, rather than being arbitrary JSON configuration fields. Images must be valid positive `rbxassetid://` URIs in the accepted shape; local file paths are not supported here. The current button handler recognizes the exact Discord invite shown above, not any arbitrary URL.

This emits a Roblox dialog response shape, not a separate custom Windows GUI. The app still controls rendering, asset access, and external-navigation confirmations. The response's attempt to request skipping a link confirmation is not a verified way to remove Roblox's warning.

### Startup notice

```json
{
  "enabled": false,
  "text": "XMODZ PROXY - Local customization active"
}
```

The handler requires the expected visibility/text schema and nonempty text of at most 300 characters. It preserves an existing visible alert's text by combining the notice and retains the original link. This is separate from the modal dialog.

### Headshots and the Plus information banner

Headshot rendering:

```json
{"enabled": false}
```

Set this only after understanding the input/resource and UI-cache limitations in [AVATAR_SUPPORT.md](#avatar-coverage-and-known-limitations). This is a neutral portrait approximation, not official full-avatar rendering.

Plus HTML banner:

```json
{"plusPage": false}
```

When enabled, the HTML handler adds a labeled local cosmetic notice to supported successful Plus page responses. It does not replace actual subscription or purchase controls. The launcher may enable embedded-browser session logging for this mode; the WebView discovery code follows the intended Player's descendants rather than arbitrary browsers.

### Badge/header settings and themes

The existing badge file merges a `defaults` object with `accounts["<user ID>"]` for the active authenticated account. Known boolean names are `plusBadgePreview`, `verifiedBadgePreview`, `staffBadgePreview`, and the separate home-header `plusLaunchPreview`. Set them to false or omit them to avoid those local visual changes. Per-account overrides take precedence over defaults.

These are cosmetic fields in limited profile/home projections. They do not change a display name or grant membership, staff identity, verification, billing status, or real account privileges. They are not instructions for altering all subscription-related responses.

Theme changes are handled as theme-only settings updates and stored under per-account `localAppThemes` in the main state file. The accepted keys are `accountTheme` and `themeType`; unrelated account settings must not be folded into this local handler. Use the identifier emitted by the actual UI rather than guessing one from a display label. Available native rendering and server entitlement remain separate concerns.

### Route map

This table lists representative matched routes to help locate the current code. Query strings, HTTP methods, account checks, and response schemas matter.

| Host and route | Handler / behavior |
| --- | --- |
| `users.roblox.com/v1/users/authenticated` | Learns the active account identity from the real response. |
| `avatar.roblox.com/v2/avatar/avatar`, `/v4/avatar`, supported `/users/<id>/avatar` variants | `LocalInventory.avatar_route` and `merge`: selected-model projection. |
| `avatar.roblox.com/v2/avatar` or `/v4/avatar` with PATCH | `avatar_write`: supported local model/config update in simulation mode. |
| `avatar.roblox.com/v1/avatar/set-wearing-assets`, `set-scales`, `set-body-colors`, `set-player-avatar-type` | Legacy local-write route recognition. Recognition alone does not establish every historical payload schema is supported. |
| `avatar.roblox.com/.../avatar-fetch` | Profile 3D avatar input projection. |
| `avatar.roblox.com/v1/avatar-inventory` | Filtered local inventory and saved-outfit rows. |
| `avatar.roblox.com/v1` through `/v4/outfits` and supported outfit actions | `local_outfits.py`: local details/list/create/wear/update/delete handling. |
| `thumbnails.roblox.com/v1/users/avatar-headshot`, supported batch headshot results | Own-account local portrait URL substitution when an image is ready. |
| `apis.roblox.com/user-settings-api/v1/user-settings` and `/v2/user-settings` | Theme-only local settings path. |
| `apis.roblox.com/modals-api/v1/modal` | Empty HomepageLaunch modal replacement when explicitly enabled. |
| `apis.roblox.com/maintenance-status/v1/alerts/alert-info` | Optional local notice projection. |
| `apis.roblox.com/profile-platform-api/v1/profiles/get`, `/user-profile-api/v1/user/profiles/get-profiles` | Narrow own-account profile/header cosmetic projections. |
| Hosts `apis.roblox.com` / `users.roblox.com`, path `/v1/users/authenticated/app-launch-info` | Supported launch schema observation and optional local membership-icon field preview. |
| `www.roblox.com` or `roblox.com`, `/plus` and `/subscriptions/PlusSubscription` | Labeled HTML banner only on matching successful page responses. |

Purchase/checkout handling has separate route heuristics and exceptions in `session_currency_proxy.py`. Do not infer that every order, cart, bundle, or future endpoint is covered from this table. Use tests and actual authorized traffic to establish a new route's behavior.


## Avatar coverage and known limitations

This document separates model/API coverage from native rendering coverage. “Included in the selected model” and “structurally round-tripped” are useful checks, but neither means “visibly correct in every game.”

### Compatibility matrix

| Component | Local model/editor/profile response path | Experimental in-game path |
| --- | --- | --- |
| Rigid accessories, hair, hats | IDs, types, and supported metadata are retained. | Selected examples were observed working; attachment/model-layout restrictions remain. |
| Layered shirts, pants, jackets, skirts, shoes | Category mapping and selected assets are represented. | WrapLayer/SurfaceAppearance candidates exist; selected layered pants were observed. Universal deformation/body fitting is not verified. |
| Torso, arms, legs, hands, feet | Body component assets are retained; bundles can expand into parts. | Complete replacement of the character's body graph is not implemented. |
| Classic heads and dynamic heads | Selected asset IDs and rig/scales/colors are projected. | Full head geometry, facial setup, and rig integration are not implemented as a general replacement. |
| Complete body bundles / purchased Looks | Supported bundle/Look expansion and local outfit snapshots exist. | An expanded asset list does not create a complete in-game body. |
| R6 / R15 | Rig choice is preserved in supported response shapes; tests cover both model shapes. | No universal conversion or replacement between rigs. Experience rules still apply. |
| Skin colors, body proportions, scales | RGB conflicts and stale projections were fixed; partial scale/color updates preserve other selected fields. | No verified universal application of local body changes to an existing character. |
| Classic shirts, pants, T-shirts | Retained in the local selected model and preview projections. | Experimental writers exist, but normal live application remains disabled after disconnect failures. |
| Classic faces and makeup | Relevant categories/asset IDs can be represented. | Not established as a universal in-game replacement or complete headshot feature. |
| Animation packs, movement animations | IDs and supported profile animation mappings are retained. | General movement-animation replacement is incomplete. |
| Equipped emotes | Per-account, validated local slots with regression coverage. | Local emote experiments have worked in prior collaborative tests; universal experience behavior is not verified. |
| Saved outfits | Local create/wear/update/delete, versioned details, and avatar-list projections are implemented. | Wearing an outfit locally does not make all its components supported in the game renderer. |

Hands and feet are not necessarily independent marketplace entries: an asset or body bundle can supply multiple rig parts. Never infer complete geometry support merely from finding one asset ID.

### Why mixed avatars occur

The server initially replicates the real character. The current local helper appends supported accessory/emote changes later. Body creation includes linked meshes, attachments, joints/constraints, scaling, wrap targets, materials, animation setup, and shared serialized data, spread across multiple messages.

If only accessories are replaced, the original torso/head/limbs can remain. Replacing an ID in an HTTP response does not replace these live instances. A game can also use a custom rig, force a body type, or replace the character itself.

The latest selected-model audit found all 20 selected IDs represented in the supported flat/profile/saved-outfit projections, with no duplicate IDs. It also explicitly reported missing in-game serializers for body/head and other categories. That is evidence of response consistency and incomplete runtime support, not proof of a matching rendered avatar.

### Owned items versus local previews

For normal replication, equip and save legitimately owned items through Roblox's real accepted flow before joining. Local simulation intercepts that write, so a local success does not prove the real avatar was updated.

`check_selected_ownership.py` performs a read-only ownership API check and writes a local report. Treat unknown/failed checks as unknown, and distinguish component-asset checks from complete bundle semantics. Do not grant or silently substitute ownership based on preview data.

An appearance cannot be declared a verified owned-item test if the selected assets were only simulated. Keep real baseline and local-preview test cases separate.

### Spawn delay

The current helper depends on data that arrives after the initial character starts replicating. There is no verified external-proxy hook to hide the character until the selected appearance is ready, and no complete initial-character graph replacement.

Implemented preparation improvements include server-only application decoding, reuse of complete same-session key files, and atomic publication retries that do not repeat decoding/building. Recorded offline preparation medians on two historical captures improved from approximately **1.455 s to 0.969 s** and **1.069 s to 0.683 s**. Authenticated server output and character results were compared in replay.

Those numbers exclude engine asset loading, the full live session wait, and the first visible frame. A later live trial recorded approximately **8.438 s from helper start to the last send**; session verification timing varied, so it is not a controlled measurement of visible improvement.

Seamless initial spawning, respawning, and switching between arbitrary games remain unverified. Reducing an arbitrary timer would not establish that they work.

### Profile images and thumbnails

- The headshot renderer supports a limited neutral head/accessory scene and selected captured mesh formats, not full official Roblox lighting, expressions, body framing, or every material.
- Saved outfits can reuse a real source outfit thumbnail when an exact supported source mapping exists. Unmapped local outfits can still have blank thumbnails.
- Generating a new PNG does not guarantee a native widget requests it immediately.

### What a complete verification would require

For each supported item and combination, compare selected IDs/types and the actual editor, profile, headshot, and game character. Check body geometry, skin colors, scales, attachment alignment, duplicates, clothing layers, and animations. Repeat on join, respawn, and game switch, including games with character restrictions.

Capture before/after visible-frame evidence and disconnect outcomes. A status JSON, a successful send, or passing serialization tests alone is insufficient. See [DEVELOPMENT.md](#development-testing-and-evidence) for current test evidence and remaining work.


## Troubleshooting and returning to normal Roblox

Keep the observation mode, local simulation, and normal Roblox session separate when testing. Change one thing at a time, and record whether the symptom is low FPS, delayed server actions, asset loading, or a disconnect.

### Check whether a project proxy is actually running

Run these read-only checks in PowerShell:

```powershell
Get-CimInstance Win32_Process |
    Where-Object {
        $_.Name -match '^python|^mitmdump|^mitmproxy' -and
        $_.CommandLine -match 'roblox_proxy\.py|session_currency_proxy\.py|auto_game_skins\.py'
    } |
    Select-Object ProcessId, Name, CommandLine

Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' |
    Select-Object ProxyEnable, ProxyServer, AutoConfigURL

netsh winhttp show proxy

Get-CimInstance Win32_SystemDriver |
    Where-Object { $_.Name -match '^WinDivert' } |
    Select-Object Name, State, PathName
```

For a normal direct setup, the user proxy is disabled, no proxy configuration URL is active, and WinHTTP reports direct access. Corporate or intentionally configured proxies are a different case; do not overwrite them without understanding the existing configuration.

The current session relay uses process redirection. Therefore, **disabled Windows proxy settings alone do not prove that interception is off**. Check the actual processes and driver too. Conversely, old `.pid`, `.keys`, or capture files on disk do not mean a proxy is active.

Stop known project helpers with:

```powershell
.\stop_currency_edit.ps1
```

If another legacy project process remains, inspect its current executable and command line before stopping its specific PID. Never kill every Python process or every process whose name contains “proxy.” Windows has unrelated system components with that word in their names.

### A leftover WinDivert driver

In one cleanup session, the project processes were absent but the mitmproxy Windows WinDivert driver remained loaded. It was stopped successfully, and a later check found no WinDivert service/driver entry.

If it happens again, first verify the driver path belongs to this project's mitmproxy installation and that no other application needs it. An appropriately authorized shell can then stop that specific driver:

```powershell
sc.exe stop WinDivert
```

Recheck state afterward. Do not delete driver files or disable unrelated adapter bindings as a generic lag fix. Stopping the driver does not prove it was the cause of a particular freeze.

### Lag with no proxy running

Players freezing and delayed actions differ from low FPS. A short connectivity test can help distinguish local router delays from internet-path behavior:

```powershell
# Replace this with the actual default gateway from Get-NetIPConfiguration.
ping -n 20 -w 1000 192.168.1.1
ping -n 20 -w 1000 1.1.1.1
```

Public ICMP ping is not a measurement of Roblox's game datagrams. A server that does not answer ping is not thereby proven unreachable. A loss-free public ping run also does not establish that a particular game server or script is healthy.

Historical cleanup checks saw timeouts in one short public test and no loss in subsequent tests. They did not prove that stopping the driver fixed the user's in-game freezes. In a later live check, Roblox had a loopback connection to another local application; that was separate from this project and was not established as the cause of lag. Do not close unrelated applications or blame them solely because they have a local listener.

For a useful comparison, test a normal client session without project helpers or other deliberately attached development tools, and compare the same symptom across experiences. Keep network problems separate from CPU/GPU/memory pressure and game-specific script errors.

### “Failed to download or apply critical settings”

Earlier conventional CA-based interception produced this error. Confirm which proxy generation is running. Repeated `[TLS ATTEMPT]` messages alone do not prove successful TLS decryption or a valid HTTP response. Stop interception and establish that normal Roblox can load before attempting a diagnostic mode again.

The current relay does not require the legacy script's CA append behavior. Old CA-file changes are a separate artifact: the stop script does not undo them. Use a known original file or an official installation repair if restoring application files; do not blindly overwrite an unknown certificate bundle.

### Error 260 or a disconnect after a local appearance change

Disable the experimental in-game path and compare an unedited session. Prior malformed property ordering and classic-clothing updates caused disconnects; the existence of later fixes does not establish all serializers are safe. Keep the session report, exact selected categories, and error time local for investigation. Do not repeatedly enable an unverified body/property mutation just because an accessory worked.

### Blank or stale appearance

| Symptom | Checks |
| --- | --- |
| Original body with new accessories | Full local body replacement is not implemented; inspect the coverage report rather than assuming an equip request was lost. |
| Missing item in local inventory | Check active account, asset metadata/category, bundle expansion, and whether the purchase route was actually simulated. |
| Blank saved-outfit thumbnail | Check for a valid source-outfit thumbnail mapping; no universal local outfit thumbnail renderer exists. |
| Headshot remains old | Inspect `diagnostics/headshot-render/status.json`, missing resources, fingerprint, and whether a new image request occurred. |
| Watcher says `sent`, appearance still wrong | `sent` is transport evidence only. Inspect unsupported assets and verify the actual frame. |

Useful local logs are `session-relay.stdout.log`, `session-relay.stderr.log`, `game-skins-watcher.stdout.log`, and the relevant per-session reports under `diagnostics/game-udp`. They can contain private information; do not upload them without review.


## Sharing this project with a friend

### What the current project can be shared as

It can be shared as documentation and a development source tree. It is not currently a portable executable or a centrally hosted service that another Player can use by entering your IP address.

The Windows process redirector, Player launch environment, local account state, model access, and experimental game-session helpers all run on the client PC. A remote HTTP proxy setting does not supply those pieces. No multi-user authentication, remote key handling, tenancy isolation, or production hosting implementation has been verified.

If you do not want to share source, these Markdown files still explain the design, but this repository does not provide a finished source-hidden client package. Do not forward a local listener to the internet as a substitute.

### Send documentation first

For a single-file handoff, send `PROJECT_GUIDE.md`. It contains the complete guide with internal navigation and no dependency on the other Markdown files.

Alternatively, share the split documentation as:

```text
README.md
docs/SETUP.md
docs/ARCHITECTURE.md
docs/CONFIGURATION.md
docs/AVATAR_SUPPORT.md
docs/TROUBLESHOOTING.md
docs/SHARING.md
docs/DEVELOPMENT.md
```

These documents contain no session keys, captured credentials, or account-specific inventory snapshots. Paths and commands are examples or describe the original machine; your friend must adapt them as explained in SETUP.

### For a source handoff

Start from a new empty staging directory. Copy reviewed root source scripts, requirements files, the documentation, and any deliberately chosen tests. This guide does not create or upload an archive for you.

Default exclusions:

```text
diagnostics/
captures/
decoded_responses/
__pycache__/
.venv/
*.pid
*.log
*.keys
session_keys.txt
```

Also exclude cookie databases, request headers, browser profiles, join tickets, memory dumps, `.mitmproxy` private material, and arbitrary downloaded archives. Some files may use other extensions, so filename filtering alone is insufficient.

The project redacts some headers in some paths, but that is not a privacy guarantee for all outputs. Decoded bodies can still contain personal or account information. Session secrets combined with captured traffic are especially sensitive.

#### Important dependency exception

Some decoder **source** dependencies currently live under the otherwise-private `diagnostics` tree:

- `diagnostics/udp-research/modern-decoder/src/`
- `diagnostics/udp-research/decoder/python/`

Inventory that source separately. Restore the expected relative source paths on the recipient machine, or deliberately refactor imports as a separate development change. Do not solve the import problem by copying all of `diagnostics`.

Preserve upstream attribution and licenses. The checked `decoder` tree has a LICENSE file; a corresponding license file was not observed at the root of the checked `modern-decoder` tree. Verify redistribution rights before including third-party source. Do not include either tree's private session keys, `.git` metadata, captures, or local test inputs just because they sit next to source.

### Settings should start clean

Do not send your existing `local-inventory.json` as the friend's initial state. It contains account-associated purchases, baselines, selections, and outfit snapshots. The code can initialize a new inventory state; identity is learned from normal authenticated traffic.

Optional cosmetics are controlled by small local JSON files. Document only the settings your friend actually wants. Examples for fresh settings:

```json
{"enabled": false}
```

This shape applies to the headshot/startup-notice/startup-modal enable switch, though notice/modal content needs the corresponding fields when enabled. The Plus information-page preview uses a different key:

```json
{"plusPage": false}
```

Do not copy personal badge/theme/account defaults indiscriminately. Cosmetic membership or identity previews do not confer real Roblox status.

### Before your friend runs it

1. Confirm Python and dependencies, including the local decoder source imports.
2. Update all hardcoded installed-player paths.
3. Begin with real observation, not unverified purchase or in-game mutation tests.
4. Keep local-only tests separate from accepted owned-item server saves.
5. Verify stop/normal-launch behavior on that PC.
6. Treat skipped private-fixture tests and missing native tests as missing evidence.

Never share account passwords, cookies, private keys, or captured session secrets to make the friend's setup work. Each PC/session should obtain its own authorized context.


## Development, testing, and evidence

### Source map

| Files | Responsibility |
| --- | --- |
| `session_currency_proxy.py` | Current local redirector, TLS record processing, HTTP/1.1 and HTTP/2 handlers, selected response edits, local mutation handling. |
| `roblox_proxy.py` | Older conventional interception/system-proxy implementation. |
| `local_inventory.py`, `avatar_model.py`, `proxy_urls.py` | Persistent account-scoped state, model validation/projection, category handling, consistent origin-form route parsing. |
| `local_outfits.py` | Local outfit create/wear/update/delete, details/list projections, purchased Look snapshots. |
| `local_headshots.py`, `read_avatar_model.py` | Limited portrait rendering and supported binary model parsing. |
| `capture_avatar_assets.py` | Authorized model/resource capture and local resource mappings. |
| `local_cosmetic_preview.py`, `roblox_webview_processes.py` | Labeled Plus HTML banner and scoping to Roblox-owned embedded browser processes. |
| `udp_capture.py` | Bounded matching game datagram collection and session markers. |
| `decode_game_quic.py`, `extract_quic_payloads.py`, `decode_game_instances.py` | Transport decode, stream extraction, partial replication/schema/instance inspection. |
| `auto_game_skins.py`, `prepare_game_skin_test.py` | New-session watcher and evidence-driven appearance-plan preparation. |
| `build_game_skin_plan.py`, `atomic_game_plan.py`, `game_skin_relay.py` | Experimental candidate construction, atomic publication, and receive-side application attempt. |
| `audit_*.py`, `check_selected_ownership.py` | Coverage, lifecycle, resource, ownership, and session-health inspection. Some need local captures. |
| `benchmark_*.py` | Offline timing comparisons; not visual latency measurements. |
| `probe_*.py`, `trace_game_crypto.py`, `disassemble_game_crypto.py`, related inspection utilities | Specialized version/session-dependent research tools, not general setup commands. Review them individually before use. |
| `test_*.py` | Unit, protocol, fixture, and regression tests. |
| `start_*.ps1`, `launch_keylog_test.ps1`, `stop_currency_edit.ps1` | Machine-specific launch and stop orchestration. |

### Latest local automated verification

On the documentation snapshot date, the command below completed with **167 tests passing in 14.654 seconds** on the existing development workstation:

```powershell
python -m unittest discover -p 'test_*.py'
```

Local output is stored in `diagnostics/body-integration-tests.stdout.log` and `diagnostics/body-integration-tests.stderr.log`. PowerShell 5.1 can wrap unittest's stderr progress output as `NativeCommandError`; inspect the Python exit code and final unittest result. Do not equate that wrapper by itself with a failed test.

This run did not launch Roblox, start interception, make a real purchase, or perform a new native join/respawn/game-switch visual test.

Some tests use private recorded captures or model/resource fixtures. Several skip when captures are unavailable; at least some fixture-dependent tests assume specific files exist. A source-only recipient cannot be promised the same test count or a passing full suite until those cases have sanitized fixtures or explicit dependency handling. Do not distribute raw private captures just to reproduce a test count.

### What the tests establish

- Supported HTTP mock responses, frame/length handling, and HTTP/1.1 / HTTP/2 behavior.
- Rejection of malformed local equipment input and preservation of previous state on supported failure paths.
- Account isolation, pending-account guards, inventory category filters, local outfits, and emote slots.
- Selected assets, RGB colors, scales, and rig consistency across supported model projections.
- Asset/model content parsing and selected mesh/attachment cases.
- Atomic plan publication behavior under transient and persistent file errors.
- Authenticated server-only decode equivalence on synthetic/recorded inputs and session-key-file selection rules.
- Structural candidate round trips for supported schema fixtures.

They do not establish complete body rendering, absence of all disconnects, native UI cache invalidation, or universal game compatibility.

### Recent implementation changes

The workspace is not a Git repository with a reliable root change history. This list describes known source changes and evidence, not an exhaustive version-control diff.

| Change | Main files | Evidence and limit |
| --- | --- | --- |
| Canonical full selected-model projection | `avatar_model.py`, `local_inventory.py`, `local_outfits.py`, `local_headshots.py` | Tests cover both rig model shapes, all six RGB channels, asset preservation, duplicate collapse, and older outfit-list/detail consistency. No new full-body game renderer. |
| Default attachment handling | `build_game_skin_plan.py`, `test_attachment_defaults.py` | Omitted default attachment CFrame uses identity; malformed explicit data is rejected; a recorded four-accessory case produces 20 structural round trips. |
| Preparation optimization | `decode_game_quic.py`, `prepare_game_skin_test.py`, `benchmark_preparation_scope.py` | Server-only application preparation and complete same-session key-file reuse preserve authenticated server output in replay. See AVATAR_SUPPORT for measured limits. |
| Atomic publication | `atomic_game_plan.py`, `build_game_skin_plan.py`, `prepare_game_skin_test.py` | Transient lock retries repeat publication only; old complete plan survives a failed replacement. |
| More honest readiness reporting | `auto_game_skins.py`, `prepare_game_skin_test.py`, `game_skin_relay.py` | Failure/status and preparation stage timing distinguish armed/sent from actual visual verification. |
| HTTP/state stability work | `session_currency_proxy.py`, `local_inventory.py`, `proxy_urls.py` | Malformed-body preservation, rollback/error responses, account guards, route normalization, and stream/session cleanup have regressions. |

Changes on disk are loaded when the corresponding Python process restarts. A passing file-based test does not prove a currently running older relay has loaded them.

### Useful local evidence artifacts

These are local references, not files to include by default in a friend handoff:

| Artifact | What it measures |
| --- | --- |
| `diagnostics/avatar-component-coverage.json` | Selected-model projection and per-component serializer coverage; visible frames are explicitly unverified. |
| `diagnostics/selected-item-ownership.json` | Read-only ownership API results for the checked account/selection. |
| `diagnostics/initial-spawn-lifecycle-audit.json` | Captured creation groups and readiness evidence. |
| `diagnostics/initial-spawn-limitations.txt` | Why a single initial packet edit does not replace the character graph. |
| `diagnostics/preparation-scope-benchmark.json` | Offline preparation timings and output-equivalence checks. |
| `diagnostics/spawn-delay-improvements.txt` | Implemented optimizations and historical live timing caveats. |
| `diagnostics/game-skin-plan.json` | Session-bound experimental plan; may reference key files and private capture context. |
| `diagnostics/game-skin-status.json` | Last relay phase/send state, not visual success. |
| `diagnostics/game-udp/<session>/auto-skin-result.json` | Preparation results, unsupported assets, waits, and timings for one session. |

Historical reports can describe a mode/process that is no longer running. Current operating-system process/driver/socket state takes precedence over their prose.

### Native verification procedure

1. Record the exact installed Player version, account test scope, experience, rig, and selection. Keep identifying data private.
2. Establish an unedited baseline with legitimately owned items saved through Roblox's normal flow.
3. Test one supported component at a time, then combinations. Confirm asset IDs/types and inspect the editor, profile, headshot, and actual game character.
4. Check geometry, colors, scales, clothing order, attachment alignment, duplicate/invisible parts, and animation behavior.
5. Repeat initial join, respawn, and game switching. Record disconnects and any experience-controlled overrides.
6. Measure the first visible correct frame separately from plan-build and packet-send times.
7. Compare with the normal baseline before attributing lag or failures to the proxy.

The supported desktop helper is working again. Actual Studio NPC tests and a side-by-side Korblox comparison were performed. These do not verify Player body packets, saved-avatar changes, or arbitrary real-game lifecycle behavior.

### Remaining engineering work

- Implement or establish a supported limitation for complete body/head/rig appearance; do not treat accessories as completion.
- Add reliable native appearance comparisons across supported categories and lifecycle transitions.
- Resolve headshot widget refresh and unsupported rendering inputs without claiming official-renderer parity.
- Verify layered clothing and animation combinations across supported rigs and experiences.
- Separate distributable decoder source and sanitized fixtures from private diagnostics.
- Replace hardcoded machine paths, create a complete dependency/environment manifest, and verify a clean installation.
- Improve shutdown orchestration without stopping unrelated applications or changing their networking.

The documentation records the current implementation and its limits. It does not mark the broader compatibility/stability project complete.

## Body preview integration update

The body parser now distinguishes torso, both arms, both legs, classic heads, and dynamic heads. Classic and dynamic heads share one slot; conflicting selections and invalid outfit updates preserve the previous valid state. R15 assets contain named body segments and rig attachments; R6 uses CharacterMesh body-slot enums and mesh/base/overlay textures. Bodies are not accessories.

`build_game_skin_plan.py` integrates two explicit **offline-only** modes: `rigid-r15` for compatible rigid visual segments and `r6-character-mesh` for unoccupied R6 mesh slots. Selection sources stay account-scoped. Unsupported skeleton changes, skinned bodies, facial replacement, and layered-clothing rebinding fail explicitly. The relay refuses body-preview plans even if their enabled field is changed. No body packets were transmitted to Player and no saved avatar was changed in this stage.

Korblox Right Leg 139607718 uses R15ArtistIntent: upper leg visible, lower leg and foot intentionally invisible. Its R6 mesh is 101851696 with overlay 101851254. The alternate R15Fixed variant incorrectly makes the lower segments visible for this intended look and is not selected by the preview.

`studio_avatar_fixture.py` exports an isolated local NPC place. `studio/AvatarBodyTests.server.luau` refuses to run outside Studio and uses normal HumanoidDescription creation. The full matrix passed 34/34 cases across two NPC generations, covering the observed full avatar, Korblox, the selected dynamic head, cached torso/arm/leg samples, combinations, and a supported Korblox clone preview. R6 cases are excluded explicitly when the asset lacks a compatible model.

Checks cover hierarchy, selected description, colors/scales, attachments, mesh/texture identity, walking/running/jumping, surviving movement, rollback, and preservation of original movement joints and mass. R15 sample animation tracks played. R6 movement passed; its animation-track playback remains untested without matching selected/recorded IDs. Explicit track playback does not prove automatic controller transitions.

The native and preview Korblox legs were visually inspected together. Maximum measured native/preview size difference was about 1.23e-7 studs; maximum primary-attachment difference was about 2.90e-6 studs, with zero rotation difference. Mesh and texture identities matched. This is not a full pixel or clothing-deformation comparison.

The Python suite passes 167 tests, retaining the original five body tests. Additional regressions cover body-slot conflicts, all five limb/torso candidate types, R6 texture/slot data, rollback safeguards, account isolation, offline arming rejection, Studio fixture projection, and chunked log collection. Private evidence is under diagnostics/studio-body-tests and must not be shared by default.

Native Studio success does not establish acceptance of proxy body/property records, arbitrary game respawns, game switching, complete headshot/profile/editor visual parity, or seamless first-visible spawning. Live experimental body changes remain blocked because the current user instruction requires explicit approval for that next stage. The broader compatibility work remains incomplete.


