# Lobby to live game: investigation and supported handoff

Inspected on 2 December 2026. This investigation reads the existing source,
local selection, and the documented public avatar API. It does not inspect
process memory, modify Player, send experimental game packets, publish a game,
purchase items, or save the account avatar.

## Finding in this project

The selection is preserved. It is stored in
`diagnostics/local-inventory.json`, under `localAvatars[activeUserId]`.
The failure is between local simulation state and the experience's character,
not the disappearance of the saved outfit.

The relevant implementation is:

1. `LocalInventory.avatar_write()` recognizes avatar mutation routes.
2. The HTTP/1 and HTTP/2 request handlers in `session_currency_proxy.py`
   intercept these mutations in simulation mode. They replace the upstream
   operation with a GET instead of forwarding the original avatar save.
3. `local_avatar_result()` calls `LocalInventory.apply_avatar()`, which saves
   the selection locally and returns `avatar_update_result()`. Its success
   acknowledgement is produced locally, not accepted by Roblox's avatar service.
4. `LocalInventory.merge()` and `profile_avatar()` project selected equipment
   into editor and profile response shapes. The latter also changes inputs to
   the profile's actual 3D preview. This is more than a thumbnail substitution,
   but remains separate from a live experience character.
5. `local_outfits.py` stores account-scoped outfit snapshots and synthetic outfit
   IDs. Those IDs are not Roblox-hosted outfits that Avatar Switcher can load.
6. The desktop service's `_save_avatar()` uses the same local persistence path.

The game does not receive a supported instruction to apply this local selection.
Changing the locally displayed balance or simulating ownership does not change
the avatar saved on Roblox.

## Current selection: independently checked

A public, unauthenticated GET to
`https://avatar.roblox.com/v4/avatar/users/{userId}?selectionTypes=AvatarModel`
returned the saved platform appearance. This endpoint is listed in Roblox's
[Avatars API reference](https://create.roblox.com/docs/cloud/reference/features/avatars).

The local selection contained 10 assets; the platform avatar also contained 10.
All 10 selected asset IDs differed from the platform avatar's IDs. Rig matched
(R15); scales and body colors differed. The inventory file's SHA-256 was unchanged
across the check. The sanitized comparison is in
`diagnostics/outfit-handoff/current.json`.

This directly establishes that the selected lobby appearance differs from the
saved platform avatar. It does not establish the exact character rendered by
each individual game: developers may apply further overrides. No new live-game
rendering, respawn, or teleport acceptance test was performed during this task.

## Why the supported API boundary matters

Roblox's server maintains the authoritative experience state, while the client
receives the runtime model and renders it. Account-avatar data and an editor
preview are not the runtime character model. See
[client-server runtime](https://create.roblox.com/docs/projects/client-server).

`HumanoidDescription` describes clothing, accessories, body parts, colors,
scales and animations. Experience code can use it to construct or change a
character, subject to rig, asset and experience constraints. It is not a
desktop API that an external proxy can call against another game's humanoid.
See [character appearance](https://create.roblox.com/docs/characters/appearance).

Private visual representations are technically possible when the experience
provides the client controller. A local cosmetic representation can follow the
gameplay character while the original is hidden locally. Server character
appearance changes normally replicate to other players; a deliberately private
visual representation can remain on the requesting client. This statement is
about visual changes, not a general claim that all client operations stay local.

The missing component for third-party games is a supported execution context
for that controller. Roblox documents client scripts as part of the experience's
script types, locations and run contexts. An ordinary visitor has no documented
universal script-installation interface. This is the architectural conclusion
from the documented [script execution model](https://create.roblox.com/docs/scripting/locations).

`CharacterAdded` and `CharacterRemoving` let experience code handle character
replacement. `LoadCharacterAsync()` creates a new character and removes the old
one. A cosmetic controller must reconnect and rebuild after those changes.
Teleporting loads the destination experience's runtime; it does not install a
controller there. See [Player](https://create.roblox.com/docs/reference/engine/classes/Player).

## Existing approaches assessed

| Approach | Result under the requested restrictions |
| --- | --- |
| Editor/avatar HTTP projections | Existing lobby feature; no live-character application. |
| Headshot/thumbnail replacement | Image changes; cannot replace the live character. |
| Shared clothing texture substitution | Partial resource experiment; cannot preserve arbitrary outfits or reliably isolate changes to one character. |
| `HumanoidDescription` and local visual controller | Supported inside a cooperating experience; unavailable as a universal visiting-player feature. |
| Existing `owned_outfit_sync.py` and `studio/LocalAvatar*.luau` | Requires creator-installed scripts and a configured owned experience. Not used as a fix for third-party games. |
| Experimental `game_skin_relay.py` and session probes | Not a documented avatar extension API. Not executed or extended for this task. |
| Normal account avatar / Avatar Switcher | Supported practical alternative, with item and game restrictions; not private local-only appearance. |

Roblox's [Avatar Switcher announcement](https://devforum.roblox.com/t/in-experience-avatar-switcher/3892696)
describes a respawn-based switch, not arbitrary runtime cosmetic injection.
Experiences may disable the feature or restrict supported avatars. It cannot
consume this project's synthetic outfit IDs or grant simulated items.

## Implemented alternative

`outfit_handoff.py` reuses the existing local selection. It provides:

- A default offline comparison with the cached upstream avatar, explicitly
  labeled as having unknown freshness.
- An optional fresh public V4 GET, without cookies, avatar writes or purchases.
- Comparisons of selected assets and recognized adjustment metadata, rig,
  scales and body colors. Decimal scale strings already used by the lobby are
  normalized before comparison. Display names, asset-list order and cached
  version IDs do not produce false equipment differences.
- An account-switch check after network I/O, bounded response size, timeout,
  and explicit failures instead of claiming that a failed refresh succeeded.
- An allow-listed JSON export and readable checklist with Roblox item links.
  Ownership is explicitly unverified. Unknown metadata, credentials and local
  transaction records are excluded.

The comparison is scoped to these recognized fields. It is not a full engine
description validator, an emote-slot comparison, an ownership checker, or proof
of live rendering. All reports set `liveAppearanceVerified` and
`universalLocalOverrideSupported` to false.

The existing desktop adds **Avatar Studio → Lobby to live game handoff**. Its
network refresh runs off the UI thread. Opening the official avatar editor
requires clicking its button; the tool never equips items there automatically.
The proxy's mutation blocking, local outfit state and runtime modes are unchanged.

This implements an inspection and manual handoff workflow, not the requested
universal private outfit renderer. No implementation satisfying the latter can
be supplied through documented Roblox functionality under the stated access.

## Test and use

1. Select the desired outfit using the existing lobby workflow.
2. Open the desktop through `start_xmodz.ps1`, then the handoff from Avatar Studio.
3. Click **Refresh saved Roblox avatar**. Review the differences and optionally
   export the checklist. A comparison never saves or equips anything.
4. To use the supported account-avatar alternative, save the local outfit,
   stop this project's simulation through Settings, and reopen Roblox normally.
   This matters because simulation mode intentionally intercepts avatar saves.
5. Open the normal Roblox avatar editor in a browser, verify the account, and
   manually equip available items you legitimately own. Set body, colors and
   scales as permitted. If an item cannot be equipped, the helper does not
   bypass that restriction.
6. Refresh the comparison. Even matching fields do not guarantee a game will
   use them.
7. Join a game that supports account avatars. Where available, use Roblox's
   **Switch Avatar** menu and its respawn options. Check the rendered outfit,
   respawn, and teleport to another place separately. Record each result.
   Custom characters or game overrides are legitimate compatibility limits.

If the requirement remains strictly private appearance, use an experience that
already provides a private cosmetic feature. Changing the normal account avatar
is normally visible to other players and is not an equivalent privacy mode.

Command-line usage from the project directory:

```powershell
.\.venv-udp\Scripts\python.exe outfit_handoff.py
.\.venv-udp\Scripts\python.exe outfit_handoff.py --refresh --output diagnostics/outfit-handoff/current.json
```

The Python executable may be replaced with the project's usual environment.
The first command is offline. The second makes a public read and writes only
the requested comparison export.

Regression command:

The targeted run completed with **54 tests passing**, including the desktop
dialog flow. The public API check above is separate from the automated tests.

```powershell
.\.venv-udp\Scripts\python.exe -m unittest test_outfit_handoff test_outfit_handoff_desktop test_xmodz_services test_xmodz_desktop test_local_outfits test_avatar_content test_session_purchase_mock
```

Coverage includes both proxy HTTP paths retaining local mutation blocking,
existing outfit saves, public GET request boundaries, local-state preservation,
account switches, stale evidence, malformed/oversized responses, cosmetic
normalization, exports, and the desktop refresh/export/link flow. These tests
are not evidence of a universal in-game outfit change.
