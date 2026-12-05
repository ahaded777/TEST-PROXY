# Avatar coverage and known limitations

This document separates model/API coverage from native rendering coverage. “Included in the selected model” and “structurally round-tripped” are useful checks, but neither means “visibly correct in every game.”

**Owned-game update, 1 December 2026:** version 64 uses Roblox's engine appearance builder for the creator-installed local visual. Compatible R15 looks and validated accessory position, rotation, and scale adjustments passed native and live checks. The persistent uploader reduced startup overhead; two live changes took 2.940 and 2.107 seconds end to end. See [OUTFIT_SYNC.md](OUTFIT_SYNC.md). The experimental arbitrary-game matrix below describes the separate unresolved proxy path, not the creator-installed renderer. Every catalog item/rig and zero-delay loading remain unverified.

## Compatibility matrix

The [body integration report](BODY_PREVIEW_WORKFLOW.md) adds offline R15 rigid/R6 CharacterMesh planning and verified supported Studio NPC cases. See [R6 Avatar Support](R6_AVATAR_SUPPORT.md) for the dedicated R6 builder, R15-to-R6 filtering, and controlled-experience R6 player workflow. This matrix's experimental in-game column refers to Roblox Player; Studio NPC success does not enable live body replacement.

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

## Why mixed avatars occur

The server initially replicates the real character. The current local helper appends supported accessory/emote changes later. Body creation includes linked meshes, attachments, joints/constraints, scaling, wrap targets, materials, animation setup, and shared serialized data, spread across multiple messages.

If only accessories are replaced, the original torso/head/limbs can remain. Replacing an ID in an HTTP response does not replace these live instances. A game can also use a custom rig, force a body type, or replace the character itself.

The latest selected-model audit found all 20 selected IDs represented in the supported flat/profile/saved-outfit projections, with no duplicate IDs. It also explicitly reported missing in-game serializers for body/head and other categories. That is evidence of response consistency and incomplete runtime support, not proof of a matching rendered avatar.

## Owned items versus local previews

For normal replication, equip and save legitimately owned items through Roblox's real accepted flow before joining. Local simulation intercepts that write, so a local success does not prove the real avatar was updated.

`check_selected_ownership.py` performs a read-only ownership API check and writes a local report. Treat unknown/failed checks as unknown, and distinguish component-asset checks from complete bundle semantics. Do not grant or silently substitute ownership based on preview data.

An appearance cannot be declared a verified owned-item test if the selected assets were only simulated. Keep real baseline and local-preview test cases separate.

## Spawn delay

The current helper depends on data that arrives after the initial character starts replicating. There is no verified external-proxy hook to hide the character until the selected appearance is ready, and no complete initial-character graph replacement.

Implemented preparation improvements include server-only application decoding, reuse of complete same-session key files, and atomic publication retries that do not repeat decoding/building. Recorded offline preparation medians on two historical captures improved from approximately **1.455 s to 0.969 s** and **1.069 s to 0.683 s**. Authenticated server output and character results were compared in replay.

Those numbers exclude engine asset loading, the full live session wait, and the first visible frame. A later live trial recorded approximately **8.438 s from helper start to the last send**; session verification timing varied, so it is not a controlled measurement of visible improvement.

Seamless initial spawning, respawning, and switching between arbitrary games remain unverified. Reducing an arbitrary timer would not establish that they work.

## Profile images and thumbnails

- The headshot renderer supports a limited neutral head/accessory scene and selected captured mesh formats, not full official Roblox lighting, expressions, body framing, or every material.
- Saved outfits can reuse a real source outfit thumbnail when an exact supported source mapping exists. Unmapped local outfits can still have blank thumbnails.
- Generating a new PNG does not guarantee a native widget requests it immediately.

## What a complete verification would require

For each supported item and combination, compare selected IDs/types and the actual editor, profile, headshot, and game character. Check body geometry, skin colors, scales, attachment alignment, duplicates, clothing layers, and animations. Repeat on join, respawn, and game switch, including games with character restrictions.

Capture before/after visible-frame evidence and disconnect outcomes. A status JSON, a successful send, or passing serialization tests alone is insufficient. See [DEVELOPMENT.md](DEVELOPMENT.md) for current test evidence and remaining work.

