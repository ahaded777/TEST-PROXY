# How the project works

The macOS port uses the same HTTP protocol/state code with mitmproxy's Mac local redirector, a portable process watcher, and direct/wrapped QUIC capture. Windows memory inspection is not used on macOS. See [MACOS.md](MACOS.md) for the current platform boundary and verification.

## Three different kinds of state

1. **Roblox server state:** real ownership, balance, accepted avatar saves, subscriptions, and experience-authoritative character behavior.
2. **Local preview state:** this project's JSON describing simulated inventory, equipment, outfits, emotes, and cosmetic preferences.
3. **Rendered state:** what the editor, profile view, headshot widget, or running experience actually draws.

These states can disagree. For example, a local response may list a selected torso while the running game's character still contains the original torso. The project must inspect each layer separately; a successful JSON rewrite cannot prove a visible result.

## Two proxy generations

### Legacy `roblox_proxy.py`

This script supports `player` and `system` modes. Its conventional HTTPS interception path can use a mitmproxy CA and append that certificate to Roblox installation `ssl/cacert.pem` files. System mode can set the Windows user proxy, commonly to loopback port **8877**, and attempts to restore its saved settings on orderly exit.

This path produced TLS/critical-settings failures in earlier trials. Installing a CA does not establish that the Player accepts the intercepted connection. Abrupt termination can also skip settings restoration. CA-file additions are not automatically removed by the current session-relay stop script.

### Current `session_currency_proxy.py`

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

### Where encryption and decryption happen

They happen on the PC running these Python helpers. The current project is not a hosted multi-user service. A friend setting an HTTP proxy address to your PC does not reproduce process redirection, local key logging, game capture, model access, or the session watcher.

Secrets are connection/session-specific, including direction-specific material. They are not one worldwide Roblox key or a reusable account-wide password. Logging out, reconnecting, or creating another connection can require new session context. Never send another person your keys as a configuration shortcut.

## HTTP response processing

The relay selects a limited set of hosts, including economy, avatar, inventory, catalog, users, thumbnail, and selected API routes as required by the active mode. It does not implement every Roblox endpoint.

Both HTTP/1.1 and HTTP/2 paths need correct message boundaries, decompression, headers, content lengths, stream completion, and cleanup. Stability work includes preserving malformed/non-JSON upstream bodies when they cannot be safely transformed, releasing completed/cancelled stream state, and dropping connection-specific parser references when TCP ends.

Local mutation handlers preserve the previous model if input is invalid or saving fails. Expected account changes during a pending request are rejected rather than applying one account's update to another.

## Avatar and inventory state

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

## Models, profile previews, and headshots

`capture_avatar_assets.py` collects supported models/resources from authorized asset traffic. It records local resource mappings and can defer work until needed files exist. Existing diagnostic files are not proof that a new account may access an asset. Authentication context used for normal asset requests is not a file to distribute.

`read_avatar_model.py` parses supported binary model representations. It is not a complete Roblox engine or a universal model loader.

Profile avatar-fetch responses can replay selected IDs, metadata, scales, colors, rig type, and supported animation mappings. Whether Roblox then renders those inputs correctly remains a separate native test.

Lobby rig switches keep R15-only items and their metadata in account-scoped `localR15SwitchBackups` while the active R6 model contains the editor's filtered selection. The snapshot is taken before filtering, so separate head/clothing updates cannot consume it prematurely. Returning to R15 restores absent compatible slots and the previous R15-only shape values unless the return request changes those values. Explicit R15 unequips and wearing another saved outfit clear stale switch state.

The native editor's PATCH response is an acknowledgement, not an avatar definition. Restoring the saved R15 model does not itself make an already mounted native editor reload that model. In the captured lobby round trip, the armor was restored in local state and fresh avatar reads, but remained absent from the existing preview; a fresh Player launch displayed the armor again. Immediate preview restoration remains unverified by the storage fix. Sanitized request replay evidence is in `diagnostics/lobby-rig-switch/`.

Own-account local avatar reads now bypass upstream conditional validators and use `Cache-Control: no-store` on HTTP/2 as well as HTTP/1. A live follow-up still showed no avatar read after the R15 PATCH, so this cache correction does not fix the native rig button's preview by itself. A local `FFlagAXEnableAvatarDataRefreshV4` trial was explicitly rejected by Player and its configuration was restored. Saved outfit listings and synthetic-ID interception now refresh their shared local state, allowing a complete R15 preset saved from another workspace process to be listed and worn without forwarding its synthetic ID to Roblox. Native wear verification is recorded separately from the rig-button failure.

`local_headshots.py` contains a small CPU renderer for supported neutral heads and selected head accessories. A selection fingerprint identifies cached PNG output. State saves wake its worker; generated image responses avoid HTTP cache reuse where possible. An already loaded native image widget may still retain its old image without making another request. The renderer cannot force that widget to redraw.

## Game traffic is separate from the HTTP avatar API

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

## Other cosmetic experiments

The code also has local profile badge/header previews, theme settings, startup notice/dialog responses, and a labeled Plus information-page banner. Their settings live in small `diagnostics/local-*.json` files.

The Plus HTML preview preserves real subscription/purchase controls. Cosmetic badge state does not grant verified/staff identity, subscription eligibility, discounts, or other privileges. Startup modal rendering uses supported response shapes seen by this client, and external links may still trigger Roblox's own confirmation UI.

