# Body preview integration and verification

Updated 30 November 2026. This is the body-support stage of the existing proxy project, not a claim of complete Player compatibility. Account ownership remains independent of local previews. No experimental body plan was transmitted to Roblox Player, and no saved avatar was modified during this stage.

For the newer 1 December native Mac selected-outfit test, modern head/scale/rotation fixes, and unresolved full-game appearance, see [APPEARANCE_INVESTIGATION.md](APPEARANCE_INVESTIGATION.md). The historical results below remain separate from that investigation.

## Implemented workflow

`body_assets.py` interprets classic head (17), torso (27), right arm (28), left arm (29), left leg (30), right leg (31), and dynamic head (79) as semantic body slots. Types 17 and 79 share the Head slot. Two different selected assets cannot occupy one slot. Editor updates and local outfit create/wear/update paths validate this before replacing the previous selection. A failed outfit update also preserves its previous name.

An R15 asset can contain several segments: an arm includes upper arm, lower arm, and hand; a leg includes upper leg, lower leg, and foot. These are checked as a group. R6 uses the matching `CharacterMesh` body-slot enum and mesh/base/overlay texture content instead. Body parts are never serialized as ordinary accessories.

The existing `build_game_skin_plan.build` now has explicit offline modes:

| Mode | Construction | Restrictions |
| --- | --- | --- |
| `rigid-r15` | Separate massless visual MeshParts welded to existing body segments; originals become invisible in the candidate. | Complete matching R15 rig; rigid meshes; verified classic scaling; compatible attachment geometry. |
| `r6-character-mesh` | Correctly slotted CharacterMesh children of an existing R6 character. | Matching R6 model; no occupied CharacterMesh slot replacement; no cross-rig conversion. |
| Default | Existing preparation behavior. | Does not silently enable body candidates. |

R15 preflight includes boundaries between separate selected assets and unchanged visible limbs. If changing dimensions would require rebuilding the animation skeleton, preparation fails instead of producing a partial body. Skinned/bone-based parts, head/facial replacement, unsupported material children, and layered-clothing rebinding are rejected by this rigid path. The R6 candidate preserves existing rig colors and scale; it is not a new R6 scaling implementation.

If the captured native appearance description already includes a requested body, the planner reports that evidence instead of appending a duplicate body preview. Description presence alone does not prove a correct visible frame.

When an account has no local selection, planning can use its own observed real avatar baseline. It does not borrow another account's inventory or substitute an empty avatar. These source choices are reported explicitly.

## Korblox handling

Korblox Right Leg, asset `139607718`, has different model variants. The selected R15 `R15ArtistIntent` geometry contains:

| Segment | Transparency |
| --- | --- |
| RightUpperLeg | 0: visible |
| RightLowerLeg | 1: intentionally invisible |
| RightFoot | 1: intentionally invisible |

Using the alternative `R15Fixed` variant would incorrectly make all three segments visible. The parser, constructor, Studio fixture, and regressions retain the artist-intent visibility.

Its R6 representation is a RightLeg CharacterMesh with mesh `101851696`, overlay texture `101851254`, and an empty base texture. This is a different rig representation, not three R15 segments renamed for R6.

## Transmission remains disabled

Body planning requires `write_output=False`. `prepare_game_skin_test.prepare` refuses to arm a body-preview mode before doing transport work. The offline exporter refuses the live `diagnostics/game-skin-plan.json` destination. The relay also refuses any plan marked as a body preview, even if someone changes its `enabled` field.

Candidates include disabled/offline markers and explicit unverified-appearance status. R15 candidates contain restoration records; their live acceptance is unverified. R6 candidates report that rollback requires character recreation. None of these markers grants ownership or enables a live body experiment.

Public constructor round trips and the current property-record decoder adapter are useful structural evidence. They do **not** prove Roblox Player accepts those property updates. A supported Studio clone cannot establish that wire format either.

## Supported Studio testing

`studio_avatar_fixture.py` exports a separate local `.rbxlx` place from the active account's observed baseline or an explicitly chosen local preview. It maps the model into normal `HumanoidDescription` properties, RGB colors, scales, accessories, classic clothing, and selected animation IDs. Uninterpreted metadata remains an explicit limitation.

The test script, `studio/AvatarBodyTests.server.luau`, refuses to run outside Studio. It creates NPCs through `Players:CreateHumanoidModelFromDescriptionAsync` with its normal verification behavior. It does not purchase anything, change saved avatars, or send proxy body packets.

The harness checks:

- Complete R6/R15 body hierarchy, unique named segments, applied description IDs, colors, and scales.
- Bound movement/animation joints and expected body attachments.
- Cached native body mesh identities, visibility, and R6 texture content.
- Asset preload results, walking, faster running, jumping, and surviving movement.
- Explicit animation-track playback where a selected or same-rig recorded sample is available.
- Two independent NPC creations per case; rigid preview rollback and preservation of original joint endpoints and assembly mass.

The rigid-preview simulation clones Roblox-loaded source MeshParts using supported Studio operations, welds them to a separate target NPC, and hides the target's original segments. A retained comparison places this preview beside a native Korblox reference for inspection.

Saved accessory order does not by itself establish layering. A real Studio failure showed a hair accessory with saved `order`/`puffiness` but no WrapLayer. The exporter now uses cached model evidence and preserves inactive metadata separately. Metadata `version: 1` identifies the metadata format, not an asset revision or spatial transform.

Structured results have run IDs and bounded chunks because Studio truncates long output lines. The collector reconstructs complete cases, rejects conflicting chunks, and reports incomplete evidence when any case is missing. A harness summary saying `complete` means execution finished; inspect `failedCases`, `incompleteCases`, and the collector's own `complete` field before claiming a pass.

## Verified results

The full local Python suite passed **167 tests in 14.654 seconds**, including the original five body tests. Capture-dependent tests ran against this workstation's existing private fixtures; a source-only recipient is not promised the same count.

The corrected full Studio matrix passed **34/34 cases** with zero failed or incomplete cases and no malformed result lines. It includes two generations of:

- Full observed avatar in R15 and R6.
- Isolated Korblox Right Leg and the selected dynamic head, each in R15 and R6.
- Cached torso, both arms, and left-leg samples in R15 and R6.
- A cached right-leg sample and a combined full-body selection in R15.
- The separate supported Korblox rigid-preview simulation in R15.

The cached right-leg sample had no compatible R6 CharacterMesh, so it was explicitly excluded from R6 rather than reported as passing. Cached sample cases are isolated creator previews, not evidence of account ownership.

R15 walk/run/jump/idle sample tracks played. R6 NPC movement passed, but R6 animation-track playback remains **not tested** because the fixture has no selected or recorded R6 animation IDs. Automatic animation-controller transitions are also not established by explicitly playing tracks.

Additional Korblox geometry comparisons found matching mesh and texture IDs, maximum size difference approximately `1.23e-7` studs, maximum primary-attachment difference approximately `2.90e-6` studs, and zero measured attachment rotation difference for the selected scale. Both native and preview NPCs were visually inspected together: the intended right lower leg and foot were absent. This is not a pixel-perfect screenshot or full clothing-deformation comparison.

The supported clone inherits native loaded texture data. A separate recorded-native regression checks that the offline Korblox catalog mesh and texture URIs also match all three native segments; clone identity alone would not establish that. This does not establish general classic-clothing composition on other body previews.

Private local evidence:

| Artifact | Evidence |
| --- | --- |
| `diagnostics/body-integration-tests.stderr.log` | Full Python regression result. PowerShell may wrap unittest stderr as NativeCommandError; Python exit status and final OK determine this run's outcome. |
| `diagnostics/studio-body-tests/native-results-v5.json` | Complete 34-case Studio matrix. |
| `diagnostics/studio-body-tests/geometry-results-v3.json` | Focused geometry/preview rerun: 4/4 cases passing, complete chunked collection, zero malformed lines. |
| `diagnostics/studio-body-tests/KorbloxGeometryComparison-v3.rbxlx` | Local NPC fixture with retained native/preview comparison. |

Keep diagnostics private. Earlier v3/v4 matrix artifacts record historical incomplete/failing attempts; they must not be substituted for the corrected matrix. Earlier geometry logs were truncated; the collector intentionally does not treat their missing case evidence as complete.

## Reproduce locally

From the workspace, export without changing any account state:

```powershell
python studio_avatar_fixture.py --source observed --output diagnostics\studio-body-tests\AvatarBodyTests.rbxlx
```

Optional `--cached-body-cases` adds separate cached-model cases. `--animation-capture` accepts an existing private capture containing observed public animation IDs; it does not export session secrets. `--inspection-only` selects the full R15 source-avatar case and the rigid preview comparison.

Open the generated place in the already installed Roblox Studio. Use **Run** (F8) for NPC simulation and **Stop** to end it. Do not publish the place or save an avatar. Collect that run's Studio log:

```powershell
python collect_studio_body_results.py '<exact Studio log path>' --output diagnostics\studio-body-tests\results.json
python -m unittest discover -p 'test_*.py'
```

Use the exact log/run rather than an arbitrary newest log: another Studio instance or plugin can keep updating an older file.

Offline candidate export is separate from running a supported NPC simulation:

```powershell
python plan_body_preview.py '<capture directory>' --avatar '<explicit avatar model.json>' --output diagnostics\offline-body-plan.json --mode rigid-r15
```

This requires the existing private schema/rig/model fixtures. Its output is not an armed plan and should not be handed to a friend's relay.

## Remaining limitations and next approval boundary

- Live Player body/property transport, real-game respawns, and switching experiences are not verified. NPC recreation is useful regression coverage, not a substitute for those lifecycle tests.
- Full dynamic/classic head replacement, facial deformation, skinned bodies, changed animation skeletons, complex proportions, and general layered-clothing rebinding remain outside the rigid body candidate.
- R6 CharacterMesh replacement of an already occupied slot and live rollback are not implemented.
- Editor/profile response consistency has automated coverage. This stage does not establish native editor/profile/game pixel equivalence or official headshot-renderer parity.
- Complete first-visible spawn and universal disconnect-free behavior are not established.
- Supported native HumanoidDescription cases can succeed even where the proxy's narrower rigid candidate is correctly rejected. Keep those results separate.

The user's current instruction requires explicit approval before experimental changes reach Roblox Player or the saved avatar. This stage therefore leaves the live body path blocked. The next live proposal must identify a finite test, the exact temporary local changes, rollback, and observed account/rig baseline before asking for that approval.

## Modified source and tests

Body interpretation and integration: `read_avatar_model.py`, `body_assets.py`, `body_preview.py`, `build_game_skin_plan.py`, `prepare_game_skin_test.py`, `game_skin_relay.py`, `plan_body_preview.py`, `local_inventory.py`, `local_outfits.py`.

Supported test environment and evidence: `studio_avatar_fixture.py`, `studio/AvatarBodyTests.server.luau`, `collect_studio_body_results.py`.

Regression coverage: `test_body_assets.py`, `test_body_workflow.py`, `test_r6_body_preview.py`, `test_studio_avatar_fixture.py`, `test_collect_studio_body_results.py`, plus the valid combined-head fixture correction in `test_avatar_stability.py`. Classic and dynamic heads are individually covered rather than incorrectly selecting two heads in one valid outfit.
