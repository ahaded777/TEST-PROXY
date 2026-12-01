# Appearance investigation, 1 December 2026

**Current scope:** the user explicitly authorized publishing the prepared creator scripts to their owned game. The selected outfit is now visibly verified in normal Roblox Player at Stage 17. See [OWNED_GAME_APPEARANCE.md](OWNED_GAME_APPEARANCE.md). The original universal proxy-only route remains unresolved.

**Published result:** version 30 first verified the selected snapshot. Version 40 now automatically syncs compatible later selections: three changes were visibly verified in the same normal Player session, without rejoining or republishing, and the selected winged outfit was restored. See [OUTFIT_SYNC.md](OUTFIT_SYNC.md), `diagnostics/owned-game-sync/live-sync-result.json`, and `live-verified-*.png`. The latest regression suite passes 273 tests with 18 unavailable-fixture skips. Arbitrary-game proxy transport remains unresolved.

The earlier investigation below records failed proxy-only tests and separate Studio tests. They predate the authorized publication and successful Player updates. Native automation permission is now working. Live toggle and respawn checks were not part of the final live acceptance session; isolated native fixtures cover those behaviors separately.

## Confirmed findings

- The current local selection contains 18 items: six body/head assets, ten accessories, and two classic clothing assets, using R15. This is local simulation state, separate from the account's saved server avatar.
- The running Player and normal HTTP proxy were inspected without restarting them. The proxy has inventory/purchase simulation enabled; neither the experimental game-skin mode nor the classic clothing resource substitution is enabled. Historical shirt substitution changed only classic textures and was disabled after the mixed outfit result.
- A genuine Mac game handshake was captured previously. Matching game application secrets were not available; HTTP/3 keys do not decrypt that `rbx-rtcio` session. No full-outfit packets have been delivered or visually verified.
- Static inspection found the normal HTTP key-log callback path, but no supported configuration for logging this Mac Player's game application secrets. Process-memory access was denied. There is no implemented alternate live full-character renderer.

The screenshot alone cannot distinguish game-specific character overrides from a local selection that was never applied to the game. The connection and implementation evidence establish that this proxy currently lacks a working full-outfit game path. This does not establish that all outfits fail on macOS generally, or that the existing Windows implementation supports every outfit.

## Changes and native tests

`body_assets.py` now recognizes modern standalone Head MeshPart models and retains visual descendants such as WrapTarget and FaceControls. Ambiguous/wrong-rig inputs still fail. This improves source-model handling; the older rigid preview still rejects skinned body replacement.

`decode_game_instances.py` reads NumberValue doubles in the observed little-endian format, with corresponding constructor support in `build_game_skin_plan.py`. Recorded body-width bytes `000000a047e1ea3f` now decode to approximately `0.84` instead of zero.

The imported decoder at `diagnostics/udp-research/modern-decoder/src/packets/value_decoder.py` now sign-extends the three packed 15-bit quaternion components correctly. Python's unlimited-width integers made the previous shift/sign checks incorrect for negative components. Tests include a separately packed negative rotation and 120 general orientations across all four omitted components. Live engine acceptance of newly constructed rotations remains unverified.

The model parser also handles native RBXM BrickColor fields. Scripts are parsed only as inert instances; their source is never read as visual data or executed.

Using the installed Studio's [documented CLI](https://create.roblox.com/docs/studio/cli), the full selected 18-item outfit passed two R15 NPC creations, including the existing asset, body, joint, and movement audits. A separate edit-mode NPC export passed the selected-accessory audit and produced:

- A public visual/rig graph containing 315 instances, 25 MeshParts, 15 WrapTargets, four WrapLayers, four SurfaceAppearances, and ten accessories.
- Bound endpoints for 15 AnimationConstraints, 14 BallSocketConstraints, ten RigidConstraints, and 19 NoCollisionConstraints.
- An engine-generated model using the supported [SerializationService](https://create.roblox.com/docs/reference/engine/classes/SerializationService). Its 314 saved instances exclude the runtime-only Status object present in the public snapshot.

These operations create isolated local NPCs. They do not save an account avatar, purchase items, publish a place, modify Roblox executables, or prove the full outfit's visible appearance in another experience. No whole-outfit screenshot comparison was completed.

## Offline graph inspection

`compile_avatar_graph.py` validates graph parentage, object references, constraint endpoints, schema fields, and constructor boundaries. It preserves HumanoidDescription colors through matching BodyPartDescription children and maps the recorded Humanoid health field explicitly. It refuses the live plan destination; the relay rejects its offline scope even if `enabled` is changed.

The selected graph's available fields pass all 315 constructor boundary checks against the historical Windows schema. InitialSize is recovered from native OriginalSize children; HSR content metadata is matched by cached mesh identity. There are **39 unresolved internal EnableSkinning fields**. They were unavailable through normal Studio property reads and absent from the engine's saved model. Values are not invented.

The strict compiler therefore refuses this complete graph. `--inspect` reports available-field coverage and missing metadata without exporting packet bytes. The result is an inspection artifact, not a ready Player replacement. The historical schema is also not proof of current Mac schema compatibility.

Private evidence under `diagnostics/studio-body-tests/`:

| Artifact | Result |
| --- | --- |
| `current-outfit-cli-results.json` | Two successful native R15 NPC creations. |
| `current-outfit-serialized-graph-results.json` | Successful edit-mode snapshot and engine serialization. |
| `current-outfit-native.rbxm` | Engine-saved local NPC model. |
| `current-outfit-visual-graph-edit.json` | Current public snapshot with constraint references and unreadable fields. |
| `current-outfit-graph-inspection.json` | 315 available-field constructor checks; 39 unresolved fields; no exported packets. |

Earlier graph exports and stalled CLI attempts are not substitutes for these results. Keep all private diagnostics and native logs local.

## Regression result and remaining work

`.venv/bin/python -m unittest discover -p 'test_*.py'` completed with **242 tests, OK, 18 skipped** for missing recorded fixtures. Focused codec, graph, and model checks also passed. These are offline tests, separate from native Studio testing.

For the requested live feature, the remaining requirements are a working authenticated game replication path on this Player, the actual current-session schema and original character graph, complete supported body/accessory rebinding, and visible tests of joining, respawning, and switching experiences. The current proxy does not implement these end to end. Rejoining the same game with the unchanged HTTP-only mode cannot apply this complete outfit.

## Additional live investigation on version 749

A later test triggered Roblox's own automatic update from `0.748.0.7481526` to `0.749.0.7491426`. The first requested join was lost during that update and the app returned to Home. The proxy was relaunched using its existing SIGPIPE-safe UDP capture mode and the same saved experience was reopened. A native window capture confirmed successful arrival at Stage 17 and the original brown-haired character: **the selected full outfit still did not appear**. The source selection was preserved, and no appearance injection was enabled.

The new `inspect_game_handshake.py` reads public QUIC Initial negotiation from a capture. It does not open traffic-key files, decrypt application data, or contact a server. It checks fragmented/overlapping handshakes and coalesced packets. The fresh version-749 capture offers:

- ALPN `rbx-rtcio`, TLS 1.3, and X25519 key exchange.
- Only `RawPublicKey` in the offered server certificate types; the selected certificate extension itself remains encrypted. This is distinct from normal X.509 certificate-chain authentication, as specified by [RFC 7250](https://www.rfc-editor.org/rfc/rfc7250).
- Selected cipher suite `AES_256_GCM_SHA384` in the public ServerHello.

This is stronger evidence about the actual negotiation than inferring it from binary strings. It does not supply a private key or establish that an alternative proxy can authenticate. Inspection of the installed aioquic TLS implementation found normal certificate-based termination; no RPK termination path was implemented in this project.

The same updated-client run produced two independent results:

| Capture | Authenticated result |
| --- | --- |
| `20261201-031138_424a3f6a` | Game transport: four Initial packets; no matching logged traffic secrets; zero application packets decrypted. |
| `20261201-031142_98a36fac` | HTTP/3: 301 application packets decrypted with zero authentication failures at the time of the check. |

This confirms that general HTTP key logging is functioning while game traffic remains unavailable on version 749. Older version-748 static addresses are not reused as version-749 addresses. New static evidence is stored separately in `diagnostics/reverse-engineering/macos-749-tls-paths/` with its binary hash.

`trace_macos_tls.py` now follows bounded interleaved ADRP/ADD/register-copy address construction. It invalidates overwritten registers, handles caller-saved clobbers, and stops at unanalysed branches. Static candidate field-store scanning found no direct nonzero `+0x3f8` stores in the examined version-748 transport vicinity; this is a limited negative result, not proof that every possible callback path was resolved.

`game_join_metadata.py` adds passive field-shape inspection for normal captured HTTP/1.1 and HTTP/2 game-join responses. Tests verify forwarding and that field values are not saved. The actual native join response was **not** observed through those parsers in this run, so no claim is made about its authentication fields. The observer does not change join responses or server identity checks. Roblox's [published local flag allowlist](https://devforum.roblox.com/t/allowlist-for-local-client-configuration-via-fast-flags/3966569/) also provides no supported game-key logging override among its listed flags.

Additional private evidence:

- `diagnostics/reverse-engineering/public-handshake-20261201-031138_424a3f6a.json`
- `diagnostics/reverse-engineering/public-handshake-20261201-031142_98a36fac.json`
- The capture directories' `quic-report.json` files.
- `diagnostics/join-observer-updated-run.json` and `diagnostics/join-observer-updated-launch.log`.

The current regression run completes with **252 tests, OK, 18 skipped**. The proxy remains in passive UDP capture with local inventory/purchase simulation; neither full-outfit injection nor the earlier shirt-only preview is enabled. The fresh session's packet appearance path remains unresolved.
