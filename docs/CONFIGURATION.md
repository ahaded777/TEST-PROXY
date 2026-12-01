# Configuration and matched routes

These settings control existing local code paths. A JSON file alone does nothing unless the relevant relay/editor mode is running and the Player makes a matching request. This is a reference to this version's code, not an official or exhaustive Roblox API specification.

## Local files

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

The Windows desktop Settings page can enable the cached local headshot renderer. Its custom balance controls and persistent spending wallet are described in [Custom Robux Display](CUSTOM_ROBUX_DISPLAY.md) and [local purchases](LOCAL_PURCHASE_WORKFLOW.md). The desktop starts separately with `start_xmodz.ps1`.

## Startup dialog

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

## Startup notice

```json
{
  "enabled": false,
  "text": "XMODZ PROXY - Local customization active"
}
```

The handler requires the expected visibility/text schema and nonempty text of at most 300 characters. It preserves an existing visible alert's text by combining the notice and retains the original link. This is separate from the modal dialog.

## Headshots and the Plus information banner

Headshot rendering:

```json
{"enabled": false}
```

Set this only after understanding the input/resource and UI-cache limitations in [AVATAR_SUPPORT.md](AVATAR_SUPPORT.md). This is a neutral portrait approximation, not official full-avatar rendering.

Plus HTML banner:

```json
{"plusPage": false}
```

When enabled, the HTML handler adds a labeled local cosmetic notice to supported successful Plus page responses. It does not replace actual subscription or purchase controls. The launcher may enable embedded-browser session logging for this mode; the WebView discovery code follows the intended Player's descendants rather than arbitrary browsers.

## Badge/header settings and themes

The existing badge file merges a `defaults` object with `accounts["<user ID>"]` for the active authenticated account. Known boolean names are `plusBadgePreview`, `verifiedBadgePreview`, `staffBadgePreview`, and the separate home-header `plusLaunchPreview`. Set them to false or omit them to avoid those local visual changes. Per-account overrides take precedence over defaults.

These are cosmetic fields in limited profile/home projections. They do not change a display name or grant membership, staff identity, verification, billing status, or real account privileges. They are not instructions for altering all subscription-related responses.

Theme changes are handled as theme-only settings updates and stored under per-account `localAppThemes` in the main state file. The accepted keys are `accountTheme` and `themeType`; unrelated account settings must not be folded into this local handler. Use the identifier emitted by the actual UI rather than guessing one from a display label. Available native rendering and server entitlement remain separate concerns.

## Route map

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

