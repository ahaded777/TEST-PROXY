# R6 Avatar Support & Controlled Experience Integration

## Why `construct_r6()` in `body_preview.py` is offline-only

`body_preview.construct_r6()` is intentionally restricted to offline candidate generation for five technical reasons verified in the codebase:

1. **Legacy tag encoding:** `construct_r6()` uses `make_instance(..., new_tag=0xc2)` instead of `0.749` `ea_lz4` (`0xe1`).
2. **No slot replacement/deletion:** It rejects replacing an already occupied `CharacterMesh` (`Existing R6 CharacterMesh replacement/deletion is not validated`) and provides no live rollback (`rollback_requires_character_recreation: True`).
3. **Partial scope:** It emits only `CharacterMesh` entries for body slots `27..31`, without classic `Head` (`17`), `Face` (`18`), `Shirt` (`11`), `Pants` (`12`), `TShirt` (`2`), `BodyColors`, or rigid accessories.
4. **Strict matching guard:** It refuses any cross-rig conversion (`if live_rig != 'R6' or playerAvatarType != 'R6'`).
5. **Relay & transport guards:** `build_game_skin_plan.py`, `prepare_game_skin_test.py`, and `game_skin_relay.py` explicitly refuse to arm or transmit `r6-character-mesh` plans to third-party servers.

## Dedicated R6 Implementation (`r6_avatar_builder.py`)

`r6_avatar_builder.py` provides XMODZ's R6 rig construction, cross-rig conversion, and controlled-experience export:

- **Valid 6-part R6 structure:** Validates `HumanoidRootPart` + `Head`, `Torso`, `Left Arm`, `Right Arm`, `Left Leg`, `Right Leg`, all 6 standard `Motor6D` joints (`RootJoint`, `Neck`, `Left Shoulder`, `Right Shoulder`, `Left Hip`, `Right Hip`), and standard R6 attachments.
- **Asset resolution & filtering:**
  - Keeps classic clothing (`Shirt` `11`, `Pants` `12`, `TShirt` `2`), `Face` (`18`), classic `Head` (`17`), RGB `bodyColors`, and compatible rigid accessories (`8, 41..47, 57, 58, 76, 77`).
  - Resolves cached `R6` `CharacterMesh` manifests for body slots `27..31` via `body_assets.describe(..., 'R6')`.
  - Explicitly filters incompatible R15-only assets into `incompatible_assets`: `DynamicHead` (`79`), layered clothing (`64..72` and any cached `WrapLayer` models), R15-only `MeshPart` limbs with no `R6` `CharacterMesh` (such as `IShowSpeed Egg`), R15 animation packs (`48, 50..55, 78`), and `bodyType`/`proportion` scales.
  - Preserves the caller's original selected outfit untouched (`copy.deepcopy`).

## Pipeline Integration

- `avatar_rig_adapter.py`: `adapt_avatar_for_target(..., 'r6')` delegates directly to `r6_avatar_builder.build_r6_character()`.
- `xmodz_services.py`: Exposes `build_r6_avatar()` and `export_r6_experience()`, and `export_studio_preview()` automatically adapts `R6` selections via `r6_avatar_builder`.
- `prepare_owned_game_preview.py`: `config_from_state()` automatically adapts `R6` selections instead of raising on R15-only layered items.
- `build_game_skin_plan.py`: Automatically classifies the server rig (`body_assets.classify_rig`) and attaches `r6_compatibility` when an `R6` capture is inspected. In `live_body_mode='r15-0749'` on `ea_lz4` servers, compatible `R6` lobby selections (e.g., `Korblox Deathspeaker Right Leg` + classic clothes + accessories) adapt cleanly onto live `R15` server rigs (`live_body_rig_adapted: {'from': 'R6', 'to': 'R15'}`), while live `R6` `ea_lz4` server rigs route to `body_0749.construct_0749_r6_body` (`CharacterMesh` replacement/deletion).

## Controlled R6 Experience vs Third-Party R6 Games

- **Controlled experience / Studio (`studio/R6LiveAvatar.server.luau` + `studio/R6CameraSync.client.luau`):**
  - Uses Roblox's documented `Players:CreateHumanoidModelFromDescriptionAsync(desc, Enum.HumanoidRigType.R6)` on `Players.PlayerAdded` / `CharacterAdded`, applies the converted R6 `HumanoidDescription`, swaps `player.Character`, rebinds the client camera, and verifies the 6-part R6 rig, joints, and `ContentProvider:PreloadAsync` asset loading.
  - Launch locally with `.\start_r6_experience.ps1 -OpenInStudio`, then press **F5 (Play)** to play as your R6 character or **F8 (Run)** for the automated R6 NPC verification log (`R6_LIVE_AVATAR_RESULT`).
- **Third-party R6 games:**
  - Visiting players do not have server-side script execution (`ServerScriptService`) to call `CreateHumanoidModelFromDescriptionAsync` or `Humanoid:ApplyDescriptionAsync` in another creator's game (`docs/LOBBY_TO_GAME_HANDOFF.md`), and XMODZ intentionally does not modify your Roblox account.
  - When a Player-Choice server spawns an `R15` rig while your lobby selection is `R6`, XMODZ applies your compatible clothes, accessories, colors, and R15-backed body parts onto the live `R15` rig (keeping server R15 joint geometry where the server did not spawn `R6`). When an `ea_lz4` server spawns an `R6` rig, `construct_0749_r6_body` updates `CharacterMesh` slots (`BodyPart` `27..31`, or `BlockyR6Default` for empty `R6` body folders), standalone `SpecialMesh` heads (`17`/`79`), clothing, accessories, and body colors locally (`live_0749_r6_body`). When a server uses SLIM replication (`SlimShell`), `construct_0749_slim_description` updates the character's `HumanoidDescription`, `BodyPartDescription`, `AccessoryDescription`, clothing, and colors (`live_0749_slim_description`), and also updates a matching `BotSkins/user_<uid>` companion rig when replicated (visual acceptance on SLIM compositors still requires live in-game verification).
