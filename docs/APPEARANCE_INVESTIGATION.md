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

## Windows continuation, 2 December 2026

The installed Windows Player is `0.749.0.7491426`, SHA-256
`4011637bb0c8f167a263224ce1d2dc931f8b72fc325b7f57f29c1deef8db62b9`.
An isolated `.venv-udp` was created using the locally installed Windows Python
3.12.10. `requirements-windows-udp.txt` records the tested compatible package
versions, including the previously undeclared `lz4` dependency. This does not
claim that the interpreter is the latest security patch. Decoder discovery now
supports the transferred `New folder/udp-research` source trees without copying
adjacent private files. An explicit `XMODZ_DECODER_ROOT` takes precedence.

A direct Prison Life join and a subsequent passive-capture join both reached a
visible inmate character in native Player. No appearance rewrite was enabled.
The selected local 14-item R15 outfit remained a separate local selection.
These joins do not establish outfit compatibility with this game's character.

Capture `20261202-010539_cf49baac` has a fresh `rbx-rtcio` handshake and
AES-256-GCM/SHA-384 application traffic. Ordinary read-only Windows process
access authenticated both same-session application secrets in 3.4 seconds.
The first bidirectional decode authenticated 6,917 packets with zero failures;
a subsequent server-only decode authenticated 7,548 packets with zero failures.
Extraction found 12 server streams, no overlap conflicts, and no unsupported
QUIC frames. Keys, decrypted payloads and captures remain private local data.

The remaining blocker is now replication decoding, not access to transport
keys. The current stream inventory contains `a9` and `ea` envelopes and no
legacy `c3` envelopes. A current schema was recovered, but the normal character
decoder still returns zero instances and no own-character reference. It now
reports `current_replication_layout_unsupported` explicitly.

`inspect_current_replication.py` performs a separate offline investigation with
an explicit creation-tag hypothesis. Searching `e1 01` finds candidate records
for character-related classes, but also many rejected or ambiguous records.
They are **not** a verified graph. The local player's public name and appearance
ID occur in a schema-matching Player candidate; parsing fails at
`ChararacterRegionId` (type 22). Its value starts with a NaN float pattern.
Trying a four-byte sentinel or a ten-byte vector layout did not consistently
validate the complete Player records. Neither hypothesis was installed as a
wire codec. The existing type-68 User field assumption also remains unverified
for this capture. Do not guess vector values or skip unknown field lengths to
make the record appear valid.

The diagnostic exception retains an unaccepted boundary candidate for offline
inspection while the ordinary decoder still rejects it. Candidate trials have
isolated caches, and reports omit property values and raw bytes. The relay
explicitly rejects `offline_current_layout_inspection` even if its enabled bit
is changed. Completeness guards and body-plan restrictions remain intact.

Private evidence: `diagnostics/windows-udp-live/`, the capture's
`replication-layout-report.json`, `current-layout-inspection.json`, and
`quic-secret-probe-report.json`. No live accessory proof, full outfit proof,
respawn test, second-game outfit test or first-visible-frame timing has been
achieved in this continuation. The next capability required is a validated
current-build record/value decoder and own-character graph before any live
candidate can be armed.

### Second Windows session and bounded code inspection

A later Desktop join in **[UP] Just a baseplate.** visibly showed the original
platform avatar, rather than the selected local outfit. Its fresh game capture
`20261202-145259_6dc09904` authenticated both application secrets through ordinary
read-only access to that exact Desktop process. The probe took 2.5 seconds. The
recorded server-only decode authenticated **1,718 packets, zero failures**.
Neither keys nor schema from the earlier Prison Life session were reused.
The current character decoder again found no own-character graph; the observed
stream tags include `a9` and `ea`. This is a second transport/normal-join result,
**not** a second successful outfit-render test. The saved native frame is
`diagnostics/windows-udp-live/passive-baseplate-desktop.png`.

`inspect_windows_property_reader.py` validates the PID's module against the
resolved installed Desktop executable and records its hash. It uses ordinary
query/read access, skips guarded or uncommitted code pages, and saves bounded
code-site disassembly rather than memory dumps. It does not change protections,
write memory, inject code, attach a debugger or automatically elevate access.
Optional dependencies are in `requirements-windows-inspection.txt`.

This inspection found readable property-update code and its value dispatch.
For this binary only, the dispatch at RVA `0x49508e0` maps type 22 to RVA
`0x4951791`, which calls the float reader at `0x1cd0c40` three times. That float
reader consumes four little-endian bytes unconditionally. Thus this **generic
property-update** path consumes 12 bytes for that vector. It does not prove that
the constructor uses the same path; it does not justify a NaN sentinel shortcut
or establish a complete constructor codec. The saved schema was independently
decoded again from this capture and matched the earlier JSON exactly.

The type-68 dispatch calls RVA `0x4baa0f0`. That requested page was guarded and
was skipped, both in the original process and in a normally joined new process.
Its body was **not read**. Missing spans are explicitly omitted from disassembly;
zero placeholders are never treated as instructions. The readable caller alone
does not establish the User field's format. This is a concrete limit on this
inspection path, not a claim that all possible protocol analysis is exhausted.

Windows URI launch testing also exposed a Microsoft Store installation of
Roblox with the same process name. The Desktop executable was then invoked
directly and its fresh keys authenticated its own capture. No default protocol
association was changed. Future captures now record the redirector's Player PID
in session markers and packet metadata. The key probe rejects a recorded PID
mismatch **before** process-memory access. Older captures without that metadata
are not retroactively assigned a PID; the same-session authentication evidence
above remains distinct from this new provenance check.

The full Windows regression run after these changes completed **415 tests,
OK, 26 skipped**. The two fewer skips than the preceding run reflect the newly
installed optional inspection dependencies, not a claim that absent private
fixtures were supplied. Full bodies, heads, layered-clothing replacement and
the requested movement/equip/removal/respawn lifecycle remain unimplemented or
unverified. The smallest missing capability remains a validated constructor
property/value decoder for this build, followed by an identified own-character
graph; the current output is deliberately not armable.

### Constructor-specific follow-up

Further ordinary read-only code inspection followed the current binary's
`DeserializedNewObjectItem` RTTI to its vtable at RVA `0x729b538`, its initializer
at `0x4abe180`, and a caller in the constructor reader near `0x4ac38a2`.
The readable caller invokes a property-group reader at `0x4ac1440` twice, with
different mode arguments. This is useful evidence that the constructor path
must be investigated separately from the generic property-update value path.
It is not a recovered constructor field format.

The property-group reader's requested pages were guarded/unreadable through
ordinary access. They were skipped without changing protections. Its missing
body prevents this inspection from explaining the current Player record's
property/value boundaries. The constructor codec was therefore **not changed**,
and no guessed length, relaxed boundary check or new live plan was installed.
The inspector now supports bounded image-relative vtable references and direct
call-site references, with tests that do not access or execute Player code.
The original body seen in the supplied screenshot remains an unresolved live
feature failure, not a successful appearance result.

### Preparing the currently selected TV-head outfit

The current selection contains 14 assets: six Y2K Guy R15 body/head components,
one classic Pants asset, and seven rigid/layered accessories (including the TV
cat head, puffer jacket, and black/red leg armor). None were present in the
runtime model directory at the start of this check. One older transferred bag
model existed in a separate directory; it was not used as evidence of current
asset access.

An unauthenticated normal request for the TV-head model returned 401. A bounded
asset-preparation run then enabled the existing authenticated native-request
capture path. It successfully saved and parsed **all 14 currently selected
models** in `diagnostics/avatar-models/`. The six selected body/head models also
passed `body_assets.describe(..., 'R15')`. Captured credentials remained in RAM;
there were no real purchases, account-avatar writes, or appearance injections.

This removes the missing-source-model prerequisite for this particular outfit.
It does **not** solve the constructor decoder or implement body replacement.
The original serialized model property names were also checked: they contain
skinning/cage metadata but no `EnableSkinning` property. No value for that hidden
field was invented. Private reports are `current-selected-models-report.json`
and `current-model-skinning-fields.json`. The selected-outfit fingerprint was
checked separately and differs from the older investigation checkpoint. No
temporary outfit was substituted or old checkpoint restored. The current
selection and its 14 available source models were retained.

### Character-event identification check

`inspect_character_events.py` tests a separate offline identification hypothesis:
Player appearance-ID candidates linked through schema-typed character events.
The Prison Life capture contains matching CharacterAppearanceLoaded candidates,
but their Model creation headers were not independently corroborated. The
baseplate capture did not produce a matching character event candidate through
this reader. AppearanceId is not authoritative UserId evidence. Consequently
neither capture is promoted to a verified own-character graph, no plan is
written, and nothing is sent. Seven focused event/inspection guard tests passed.

### Constructor writer follow-up

The installed binary's static MSVC RTTI also identifies `NewObjectItem` at
vtable RVA `0x72a0540`, with a writer entry at `0x4ac25e0`, and
`SharedNewObjectItem` at `0x72a0740`. These image-relative locations belong only
to the recorded Windows binary hash; they are not live absolute addresses.
An ordinary query/read inspection of `0x4ac25e0` in the current Desktop process
read zero bytes and skipped two guarded pages. No protection was changed and
no writer instructions were recovered. The private result is
`diagnostics/reverse-engineering/windows-749-new-object-writer/report.json`.
The opposite-direction writer investigation therefore did not resolve the
constructor codec and did not produce an appearance fix. Do not repeat this
same guarded read without a new, independently justified hypothesis.
