# macOS setup and port status

Updated 30 November 2026. The development machine is Apple silicon with Python 3.12.16. Native launch through the UDP relay and a game join have been verified. A separate HTTP resource preview has visibly applied the selected classic shirt in a native game. Complete local in-game outfit replacement is still incomplete.

## Setup and commands

From the project directory:

```bash
./setup_mac.sh
./start_currency_edit.sh --check
./start_currency_edit.sh --observe-avatar --capture-game-udp --dry-run
```

Setup creates or reuses `.venv` and installs `requirements-mac.txt`. It requires Python 3.12, available as `python3.12` or through `ROBLOX_BOOTSTRAP_PYTHON`. It does not start interception. Both `--check` and `--dry-run` leave running processes untouched; they check files/imports rather than native networking or rendering.

The launcher discovers `/Applications/Roblox.app` or `~/Applications/Roblox.app`. Override with `--player '/path/to/Roblox.app'` or `ROBLOX_PLAYER`. `ROBLOX_PYTHON` selects another existing Python environment for the shell wrappers.

Observation, including bounded UDP capture:

```bash
./start_currency_edit.sh --observe-avatar --capture-game-udp
```

Display and inventory simulation:

```bash
./start_currency_edit.sh --balance 1337
./start_currency_edit.sh --simulate-inventory
```

Inventory simulation uses the client's normal asset downloads. Extra model capture is opt-in with `--capture-avatar-assets`, and is also enabled for local headshot rendering, classic-clothing preview, or local game skins. This avoids duplicate resource collection during normal catalog browsing. Observation cannot be combined with inventory/purchase simulation or local game skins. `--capture-purchases` observes and forwards genuine purchase responses; it rejects simulation combinations.

Stop this workspace's helpers:

```bash
./stop_currency_edit.sh
```

Shutdown verifies each helper's script path, requests interruption, and bounds its wait. It stops the watcher too. Player remains running; reopen Roblox normally to establish a fresh session. Stale PID files do not authorize stopping another workspace's processes.

## Native launch and capture

HTTP-only modes use an explicit local proxy on port 8877 and app-scoped LaunchServices environment settings. UDP capture and experimental game skins use mitmproxy's process redirector. The launcher waits for the relay's running hook before restarting the installed Player and its verified menu-bar helper.

The macOS redirector was observed closing a multi-destination STUN socket. A direct launch with Python's default signal restoration then exited with SIGPIPE. UDP launches now preserve the Python parent's ignored SIGPIPE disposition in that child using `restore_signals=False`. Normal HTTP-only launches retain their LaunchServices path. The fix does not change the installed Roblox application or the login environment.

The native observation run passed: the main Player stayed alive, joined an experience, and produced a RUPP-wrapped `rbx-rtcio` ClientHello. A later process check verified the same main process and relay still running; the current native log contained a successful join and no disconnect event. No experimental appearance packets were sent.

The earlier mitmproxy extension control-channel failure was resolved through an authorized restart of that specific extension. Network-extension installation/approval remains mitmproxy's native workflow. The launcher does not change system security settings or install a CA. See [mitmproxy local capture](https://docs.mitmproxy.org/stable/concepts/modes/#local-capture).

## Experimental classic clothing resource preview

```bash
./start_currency_edit.sh --simulate-inventory --simulate-purchases --local-clothing-preview
```

This separate HTTP path compares the active account's real and selected Shirt/Pants model templates. It changes matching asset-delivery CDN locations to those normally returned for the selected clothing images. It supports the observed v3 batch shape, older location arrays, and direct redirects, including compressed HTTP/1 and HTTP/2 framing. Missing inputs, failed asset responses, unrelated resources, and unresolved destinations retain their original responses.

A live run rewrote both clothing-image locations. A Roblox-window capture visibly confirms the selected shirt's scorpion torso and arm patterns; the original Pal Hair and body remain. Pants were not separately confirmed in that frame. The user reported an appearance different from both the complete selected outfit and the previous default. This is a mixed appearance, not full outfit success. Evidence: `diagnostics/reverse-engineering/native-clothing-preview-validation.json` and its screenshot.

This is a shared-resource preview: other locally rendered characters using the same original images can also change. It cannot create a missing shirt/pants instance, add accessories, replace a body/head graph, or change attachments. The selected hair uses a different handle type, scale, and attachment frame from Pal Hair; simply replacing its download location would not produce a correctly fitted hair instance. It does not require game-session TLS keys, change server ownership, or modify installed client files.

Only asset locations normally returned by authorized reads are used. Signed URLs and account headers remain in memory; the status file contains counts and verification flags. The explicit flag enables this experiment; ordinary proxy launches keep it off.

## What still prevents in-game appearance

The game capture has four authenticated QUIC Initial packets and a complete ClientHello. The ordinary key log contains no matching game-session secrets, so zero game application packets authenticate. HTTP/3 captures from the same run do decrypt, confirming that HTTP key logging works independently. The public handshake identifies the offered transport; it does not verify character replication or appearance changes.

Read-only static ARM64 inspection found one `SSLKEYLOGFILE` string reference. Its file-open, line-buffering, close, enabled check, and write sequence is consistent with [libcurl's key logger](https://raw.githubusercontent.com/curl/curl/master/lib/vtls/keylog.c). That attribution is an inference from instructions and the reference source. A game-transport key logging configuration has not been recovered. The ordinary macOS task-port check was denied. A subsequent check with normal administrator authorization was also denied (kernel result 5); no process memory was read, and no executable or security setting was modified.

The experimental `--local-game-skins` option starts the portable watcher and its accessory/emote preparation workflow. It disarms old plans first. Preparation requires current authenticated game keys, decoded schema and own-character records, and selected model resources. On macOS it uses keys normally emitted locally; the Windows memory-inspection fallback is not ported or invoked. Missing game keys currently stop this pipeline.

Full outfit support also needs general live writers for body graph replacement, dynamic heads/face binding, classic clothing, movement animations, and respawn/selection replacement. Body candidates remain offline and are rejected by the live relay. The current local selection contains 18 items, all with cached and successfully parsed model files. Four selected models use XML RBXMX; the common visual loader now reads both XML and binary formats. A historical offline replay constructs all ten selected accessories. Classic body/head/clothing live support remains incomplete. Editor success is not game rendering success.

The exported supported Studio fixture `diagnostics/studio-body-tests/MacFullAvatarChecks.rbxlx` contains 13 cases across R6/R15 and has not been run as that complete matrix on this Mac. A newer selected-outfit R15 fixture passed two native Mac NPC creations and a separate edit-mode graph export on 1 December; full live-game appearance remains unresolved. See [the current investigation](APPEARANCE_INVESTIGATION.md). Historical Windows Studio results are separate evidence.

## Native game TLS call-path analysis

```bash
.venv/bin/python -m pip install -r requirements-reverse-mac.txt
.venv/bin/python trace_macos_tls.py
```

The optional tracer reads the installed ARM64 executable and writes static function disassemblies and reference reports. It decodes the Mach-O function-start table and scans conservative ADRP/ADD, ADRP/LDR, and direct-branch patterns. `--function 0x...` adds a known unslid static address for inspection. It does not attach to Player or change its code.

The inspected client contains OpenSSL 3.5.0. The game TLS context constructor calls the normal context allocator, identified independently by its `SSL_CTX_new_ex` error literal. Its instruction path omits the environment key-log setup present in the corresponding OpenSSL source when that build feature is enabled. The secret-formatting helper returns without formatting when its context callback is null and contains no built-in file-log branch. Together these are consistent with `OPENSSL_NO_SSLKEYLOG`; build flags were not directly recovered.

One direct call to the key-log callback setter was found, in the HTTP/libcurl-compatible setup. Its callback forwards to the previously identified HTTP line writer. No supported configuration enabling a game key log was recovered. This supports the observed absence of game secrets while HTTP secrets are logged. Indirect calls and unrecognized address-construction patterns remain outside this analysis; the findings are static evidence rather than an execution trace.

Detailed evidence is in `diagnostics/reverse-engineering/macos-tls-paths/game-keylog-capability.json` and its referenced assembly files. This analysis does not enable full outfit replacement. The shirt-only resource experiment remains disabled after the mixed-outfit feedback.

## Session classification and retries

Game capture accepts direct QUIC and observed RUPP envelopes. DNS ports 53 and 5353 are excluded and the normal DNS layer is preserved. A new marker starts with game replication unverified.

Public ClientHello metadata distinguishes HTTP/3 (`h3`, `h3-*`) from the observed Roblox transport (`rbx-rtcio`). HTTP/3 candidates are rejected before game key probing. Only decoded own-character evidence marks replication verified; recognizing an ALPN alone does not.

The watcher keeps pending candidates and retries eligible older sessions when keys, packets, selection state, or missing model files change. A newer CDN capture cannot strand an older game session. Backoff prevents repeated attempts against unchanged evidence. A new capture only supersedes a selected session after it contains decoded own-character evidence.

## Files and static tools

Runtime JSON, models, and keys live under `diagnostics/`. In this workspace that directory is a symlink to `New folder`; similarly named root files are separate historical copies. The launcher and relay support that symlink without copying private state. Historical Windows paths and keys cannot be reused for a new game session.

Game decoding also needs the source trees already present here:

```text
diagnostics/udp-research/modern-decoder/src/
diagnostics/udp-research/decoder/python/
```

New Mac captures exist, but older fixture-dependent tests still skip because their expected recorded schema/session fixtures are absent from the diagnostics tree. Do not copy secrets or unrelated account data just to satisfy tests.

```bash
.venv/bin/python inspect_roblox_avatar.py --output diagnostics/reverse-engineering/macos-avatar-static-report.json
```

The asset capture path accepts short legacy asset IDs, version aliases, and the observed v3 batch response with a singular `location`. Model loading reads visual XML properties and hierarchy using the same representation as binary RBXM, rejects unsupported visual encodings, and never executes embedded scripts. XML input containing entity declarations is rejected. Selected-model replay evidence is in `diagnostics/reverse-engineering/macos-selected-outfit-replay.json`.

The inspector handles thin/universal 64-bit Mach-O metadata and literal locations. The installed ARM64 build has 48 sections, 39 linked libraries, and 31 matched avatar literals. `inspect_replication_wire.py`, `analyze_player_body.py`, and `audit_headshot_refresh.py` also discover the native app. Their static evidence does not establish runtime execution or wire acceptance. The separate TLS instruction report is `diagnostics/reverse-engineering/macos-tls-logging.json`; Capstone 5.0.9 was used for that analysis.

The Plus embedded-browser process discovery remains Windows-specific. A shared macOS WebKit process is not automatically intercepted. HTML changes require a matching response through the scoped relay.

## Verification

```bash
.venv/bin/python -m unittest discover -p 'test_*.py'
.venv/bin/python -m pip check
bash -n setup_mac.sh start_currency_edit.sh stop_currency_edit.sh
```

Current result: **252 tests, OK, 18 skipped** for missing recorded fixtures. Previous dependency consistency and shell syntax checks also passed. Regression coverage includes signal inheritance, direct/wrapped QUIC, authenticated synthetic receive-side rewriting, private session keys, fragmented ClientHello handling, correct HTTP/3 classification, older-session retries, symlinked paths, process ownership, bounded shutdown, Mach-O bounds checks, modern head parsing, scale doubles, signed rotations, offline avatar graphs, public handshake inspection, and private-value-free join metadata. Synthetic test packets never leave the test process.

Sanitized native results and remaining requirements are recorded in `diagnostics/game-appearance-validation.json`. Its timestamp identifies the observation; saved files are not a substitute for a fresh process check. The successful live join establishes launch/capture stability, while visible full-outfit rendering remains unverified.
