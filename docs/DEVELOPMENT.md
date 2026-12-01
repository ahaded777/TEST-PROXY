# Development, testing, and evidence

## Source map

| Files | Responsibility |
| --- | --- |
| `session_currency_proxy.py` | Current local redirector, TLS record processing, HTTP/1.1 and HTTP/2 handlers, selected response edits, local mutation handling. |
| `roblox_proxy.py` | Older conventional interception/system-proxy implementation. |
| `local_inventory.py`, `avatar_model.py`, `proxy_urls.py` | Persistent account-scoped state, model validation/projection, category handling, consistent origin-form route parsing. |
| `local_outfits.py` | Local outfit create/wear/update/delete, details/list projections, purchased Look snapshots. |
| `xmodz_services.py` | Local-first app services for cached catalog, simulation transactions, avatar edits, outfits, emote slots, optional local headshot control, and guarded Studio place export. |
| `xmodz_desktop.py`, `start_xmodz.ps1`, `test_xmodz_desktop.py` | Tkinter desktop shell, Windows launcher, and all-page hidden GUI smoke test. |
| `resolve_roblox_player.ps1`, `roblox_webview_processes.py`, `test_roblox_player_path.py` | Dynamic Player path detection, WebView process scoping, and path resolver tests. |
| `xmodz_process_status.py`, `test_xmodz_process_status.py` | Read-only relay PID, command-line, and working-directory identity checks. |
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
| `body_assets.py`, `body_preview.py`, `plan_body_preview.py` | Semantic body slots, rig-aware offline candidates, and export without live arming. |
| `studio_avatar_fixture.py`, `studio/AvatarBodyTests.server.luau`, `collect_studio_body_results.py` | Separate supported Studio NPC fixtures, measured body/movement tests, and complete structured-log collection. |
| `start_*.ps1`, `launch_keylog_test.ps1`, `stop_currency_edit.ps1` | Machine-specific launch and stop orchestration. |

## Latest local automated verification

The latest workspace run discovered **195 tests**, with **0 failures, 0 errors, and 21 skipped** in 8.591 seconds. `run_tests.ps1` found the separate local decoder source trees and added them to `PYTHONPATH` for the run. A plain unittest discovery without them produced 10 import errors, so use the wrapper or supply the source paths explicitly. The skipped tests depend on unavailable capture fixtures. The XMODZ desktop app service behavior is tested, and the hidden Tk smoke test built all eight pages, including the new headshot setting, without starting external processes. Visual layout and accessibility still need an interactive review.

The regular Windows command is:

```powershell
.\run_tests.ps1
```

The wrapper selects `.venv\Scripts\python.exe` when available, otherwise `python.exe` on `PATH`. Use `-DecoderRoot` or `XMODZ_DECODER_ROOT` if the two external source trees are stored outside their detected locations.

Start the desktop shell on Windows with:

```powershell
.\start_xmodz.ps1
```

See [USER_GUIDE.md](USER_GUIDE.md), [COMPATIBILITY.md](COMPATIBILITY.md), and [RELEASE_NOTES.md](RELEASE_NOTES.md) for the current desktop feature boundaries and evidence.

The historical 30 November run reported 167 passing tests in 14.654 seconds. It is separate from the current run above. PowerShell 5.1 can wrap unittest's stderr progress output as `NativeCommandError`; inspect the Python exit code and final unittest result. Do not equate that wrapper by itself with a failed test.

This run did not launch Roblox, start interception, make a real purchase, or perform a new native join/respawn/game-switch visual test.

Some tests use private recorded captures or model/resource fixtures. Several skip when captures are unavailable; at least some fixture-dependent tests assume specific files exist. A source-only recipient cannot be promised the same test count or a passing full suite until those cases have sanitized fixtures or explicit dependency handling. Do not distribute raw private captures just to reproduce a test count.

## What the tests establish

- Supported HTTP mock responses, frame/length handling, and HTTP/1.1 / HTTP/2 behavior.
- Rejection of malformed local equipment input and preservation of previous state on supported failure paths.
- Account isolation, pending-account guards, inventory category filters, local outfits, and emote slots.
- Selected assets, RGB colors, scales, and rig consistency across supported model projections.
- Asset/model content parsing and selected mesh/attachment cases.
- Atomic plan publication behavior under transient and persistent file errors.
- Authenticated server-only decode equivalence on synthetic/recorded inputs and session-key-file selection rules.
- Structural candidate round trips for supported schema fixtures.

They do not establish complete body rendering, absence of all disconnects, native UI cache invalidation, or universal game compatibility.

## Recent implementation changes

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

## Useful local evidence artifacts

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

## Native verification procedure

1. Record the exact installed Player version, account test scope, experience, rig, and selection. Keep identifying data private.
2. Establish an unedited baseline with legitimately owned items saved through Roblox's normal flow.
3. Test one supported component at a time, then combinations. Confirm asset IDs/types and inspect the editor, profile, headshot, and actual game character.
4. Check geometry, colors, scales, clothing order, attachment alignment, duplicate/invisible parts, and animation behavior.
5. Repeat initial join, respawn, and game switching. Record disconnects and any experience-controlled overrides.
6. Measure the first visible correct frame separately from plan-build and packet-send times.
7. Compare with the normal baseline before attributing lag or failures to the proxy.

The supported desktop-control helper is working again. A separate Studio NPC matrix passed 34/34 cases; native Korblox and the supported clone preview were visually inspected together. These tests do not verify proxy wire acceptance or real-game respawns. The [body workflow report](BODY_PREVIEW_WORKFLOW.md) records source changes, tests, reproductions, and remaining limitations. Live body transmission remains blocked pending the user's explicit approval.

## Remaining engineering work

- Implement or establish a supported limitation for complete body/head/rig appearance; do not treat accessories as completion.
- Add reliable native appearance comparisons across supported categories and lifecycle transitions.
- Resolve headshot widget refresh and unsupported rendering inputs without claiming official-renderer parity.
- Verify layered clothing and animation combinations across supported rigs and experiences.
- Separate distributable decoder source and sanitized fixtures from private diagnostics.
- Replace hardcoded machine paths, create a complete dependency/environment manifest, and verify a clean installation.
- Improve shutdown orchestration without stopping unrelated applications or changing their networking.

The documentation records the current implementation and its limits. It does not mark the broader compatibility/stability project complete.

