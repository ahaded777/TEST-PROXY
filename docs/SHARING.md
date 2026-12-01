# Sharing this project with a friend

## What the current project can be shared as

It can be shared as documentation and a development source tree. It is not currently a portable executable or a centrally hosted service that another Player can use by entering your IP address.

The Windows process redirector, Player launch environment, local account state, model access, and experimental game-session helpers all run on the client PC. A remote HTTP proxy setting does not supply those pieces. No multi-user authentication, remote key handling, tenancy isolation, or production hosting implementation has been verified.

If you do not want to share source, these Markdown files still explain the design, but this repository does not provide a finished source-hidden client package. Do not forward a local listener to the internet as a substitute.

## Send documentation first

For a single-file handoff, send `PROJECT_GUIDE.md`. It contains the complete guide with internal navigation and no dependency on the other Markdown files.

Alternatively, share the split documentation as:

```text
README.md
docs/SETUP.md
docs/ARCHITECTURE.md
docs/CONFIGURATION.md
docs/AVATAR_SUPPORT.md
docs/TROUBLESHOOTING.md
docs/SHARING.md
docs/DEVELOPMENT.md
```

These documents contain no session keys, captured credentials, or account-specific inventory snapshots. Paths and commands are examples or describe the original machine; your friend must adapt them as explained in SETUP.

## For a source handoff

Start from a new empty staging directory. Copy reviewed root source scripts, requirements files, the documentation, and any deliberately chosen tests. This guide does not create or upload an archive for you.

Default exclusions:

```text
diagnostics/
captures/
decoded_responses/
__pycache__/
.venv/
*.pid
*.log
*.keys
session_keys.txt
```

Also exclude cookie databases, request headers, browser profiles, join tickets, memory dumps, `.mitmproxy` private material, and arbitrary downloaded archives. Some files may use other extensions, so filename filtering alone is insufficient.

The project redacts some headers in some paths, but that is not a privacy guarantee for all outputs. Decoded bodies can still contain personal or account information. Session secrets combined with captured traffic are especially sensitive.

### Important dependency exception

Some decoder **source** dependencies are separate research sources and are not installed by pip. On this workstation they live under the separate `New folder` directory within the workspace:

- `New folder/udp-research/modern-decoder/src/`
- `New folder/udp-research/decoder/python/`

Inventory that source separately. The test wrapper accepts their parent directory with `-DecoderRoot` or `XMODZ_DECODER_ROOT`. Do not solve the import problem by copying all of `diagnostics`.

Preserve upstream attribution and licenses. The checked `decoder` tree has a LICENSE file; a corresponding license file was not observed at the root of the checked `modern-decoder` tree. Verify redistribution rights before including third-party source. Do not include either tree's private session keys, `.git` metadata, captures, or local test inputs just because they sit next to source.

## Settings should start clean

Do not send your existing `local-inventory.json` as the friend's initial state. It contains account-associated purchases, baselines, selections, and outfit snapshots. The code can initialize a new inventory state; identity is learned from normal authenticated traffic.

Optional cosmetics are controlled by small local JSON files. Document only the settings your friend actually wants. Examples for fresh settings:

```json
{"enabled": false}
```

This shape applies to the headshot/startup-notice/startup-modal enable switch, though notice/modal content needs the corresponding fields when enabled. The Plus information-page preview uses a different key:

```json
{"plusPage": false}
```

Do not copy personal badge/theme/account defaults indiscriminately. Cosmetic membership or identity previews do not confer real Roblox status.

## Before your friend runs it

1. Confirm Python and dependencies, including the local decoder source imports.
2. Set `XMODZ_ROBLOX_PLAYER` when multiple installs exist; operational launchers otherwise discover Roblox/Fishstrap versions automatically. Binary-research utilities may still require local path adaptation.
3. Begin with real observation, not unverified purchase or in-game mutation tests.
4. Keep local-only tests separate from accepted owned-item server saves.
5. Verify stop/normal-launch behavior on that PC.
6. Treat skipped private-fixture tests and missing native tests as missing evidence.

Never share account passwords, cookies, private keys, or captured session secrets to make the friend's setup work. Each PC/session should obtain its own authorized context.

