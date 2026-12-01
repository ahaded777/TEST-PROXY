# Requested Roblox app appearance

**Current scope update, 1 December 2026:** the user subsequently authorized publishing the prepared scripts to their owned game. Version 40 now automatically syncs compatible selected outfits in normal Roblox Player. Three changes were visibly verified in the same Stage 17 session, and the original outfit is restored; see [OUTFIT_SYNC.md](OUTFIT_SYNC.md). The original universal proxy-only route discussed below remains unresolved. The following investigation records that earlier, narrower route.

The user's requested feature is local appearance inside joined games in the regular Roblox Player. It must not depend on Studio, publishing an experience, or changing the account's saved avatar. The earlier owned-game Studio implementation is outside this request and is not a fix for it.

**Universal proxy-only status: full selected outfits are not implemented or verified in arbitrary games.**

The HTTP proxy can change local editor/inventory responses. It does not thereby change the server-created character tree inside the game. The captured Mac game connection uses its own encrypted `rbx-rtcio` session. Available HTTP traffic secrets do not decrypt that session. A complete client character/body/accessory replacement is also not implemented.

## Additional app-only investigation

The captured HTTP/3 streams were reconstructed and decoded offline. The readable request in the version-749 capture was an asset-CDN request with an octet-stream body. It did not carry the game join route or the checked join configuration fields. Older captures did not produce complete request headers in this audit, so they are not claimed to exclude all join traffic. No requests, headers, field values, or bodies were sent elsewhere.

Private report: `diagnostics/reverse-engineering/http3-join-origin-audit.json`.

The built-in avatar switcher was also checked against Roblox's [announcement](https://devforum.roblox.com/t/in-experience-avatar-switcher/3892696). Its saved-avatar/respawn flow does not establish local replacement from simulated inventory. No avatar-switcher save request was issued.

## Partial-plan bug corrected

The existing app path could arm supported accessories or emotes while the selected body, clothing, or model files remained unsupported or missing. That is not a complete selected outfit.

- `prepare_game_skin_test.py` now refuses to arm a candidate with unsupported selected assets or deferred models. Offline inspection remains available and explicitly reports incomplete coverage.
- `auto_game_skins.py` records the incomplete selection as blocked. It can retry after relevant evidence or model availability changes.
- `game_skin_relay.py` refuses previously written incomplete plans before loading traffic keys or changing a datagram.

This corrects partial-plan handling. It does **not** supply game traffic secrets, implement full character replacement, or make the full outfit appear in Player. Existing classic texture substitution is also not a complete-outfit solution.

The regression run completed with **261 tests, OK, 18 skipped** for unavailable recorded fixtures. Five new tests cover unsupported selected bodies, pending model files, explicitly incomplete offline inspection, rejection of old partial plans, and watcher status. Passing these checks does not establish a working live outfit.

No Studio, publishing, account-avatar save, process-memory access, app binary modification, or live appearance injection was performed during this investigation. Current feature status must remain unresolved until a real Player screenshot and lifecycle tests establish the requested result.

## Native Player appearance trace

A further read-only ARM64 pass traced the installed version-749 appearance methods themselves, rather than treating HTTP response changes as proof of in-game application.

The reflected `SetCharacterAppearanceJson` binding resolves to an implementation that validates the JSON and copies the string into the Player's cached field. The copy helper was resolved through the Mach-O indirect symbol table to libc++ `std::string::operator=`, rather than guessed from an address. No character rebuild call was identified in that setter.

The native description-validation routine contains the backend/server-created-Humanoid context errors. An appearance-loading routine that references the body/layered-clothing phases calls the same context-state predicate before proceeding. Cache clearing follows separate context-dependent helpers. These findings explain why editing the app's cached description does not establish a new full in-game character. They do not identify a usable external local-override entry point.

The static reader `macho_static.py` now resolves named import stubs from `LC_SYMTAB`, `LC_DYSYMTAB`, and `S_SYMBOL_STUBS`. It validates symbol/string indices, stub stride, and universal-file offsets. Four new tests cover this parsing; the full regression run completes with **265 tests, OK, 18 skipped**. This improves native inspection, not live outfit rendering.

Private evidence:

- `diagnostics/reverse-engineering/mac-native-appearance-capability.json`
- `diagnostics/reverse-engineering/mac-player-appearance-imports.json`
- `diagnostics/reverse-engineering/mac-player-appearance-paths/`
- `diagnostics/reverse-engineering/mac-player-appearance-methods/`

All addresses are unslid and tied to the recorded binary hash. Function roles are inferred from reflection registration, literal references, instructions, and imported symbol names. Indirect calls are not fully resolved, and static analysis does not prove runtime execution. No native permission check was changed. **The requested app-only feature remains unfixed.**

## Handshake retry and stale status audit

The seven December 1 captures were inspected offline, including three game connections and four HTTP/3 connections. Each game connection had one QUIC Retry. Its authenticated ClientHello was identical before and after Retry, and neither occurrence matched an available application traffic secret. All four HTTP/3 handshakes had matching secrets. The two game captures with existing decoder session files matched the independently reconstructed final ClientHello; the remaining game capture had no saved decoder session file. This rules out a missed pre-Retry ClientHello as the cause of the missing keys in these captures. It does not establish anything about uncaptured future sessions.

The counts and matching-label results are recorded in `diagnostics/reverse-engineering/handshake-key-association-audit.json`; no random values, secrets, or packet bodies are included in that report. No packets were sent by the audit.

An older `sent` status could survive a new launch or disabling a plan. The launcher now resets the status before starting the relay. Loading a disabled plan also clears the relay's previous sent flag, packet counters, payloads, and session identity, and records an unverified disabled status. Sending a packet continues to mean only sending a packet, not verified appearance.

The regression suite completes with **266 tests, OK, 18 skipped**. The additional regression exercises the transition from a previously sent session to a disabled plan and checks that the next datagram remains unchanged. An existing captured-clothing test now explicitly skips when the current startup plan has no capture fixture. These changes improve status accuracy; **the universal proxy-only full-outfit path remains unresolved**.
