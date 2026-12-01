# Setup and commands

For the current macOS port, use [MACOS.md](MACOS.md) and `./setup_mac.sh`. The PowerShell commands and Windows environment snapshot below describe the original platform.

These instructions describe the current scripts. They do not claim that an untested friend's PC will work without changes. Read [the sharing checklist](SHARING.md) first.

## Platform and dependencies

The observed environment is Windows with PowerShell 5.1 and Python **3.12.10**. The main interception path uses mitmproxy's Windows local redirector and its driver. Python's standard library alone is insufficient.

The dependency files currently cover only part of the project:

| File or component | Dependencies |
| --- | --- |
| `requirements.txt` | `mitmproxy>=10.0` |
| `requirements-headshots.txt` | NumPy, Pillow, `DracoPy==2.2.0` |
| Current game transport/decoder path | Also needs `aioquic` and `zstandard`. |
| Process/soak monitoring | `psutil`. |
| Optional binary-inspection utilities | Some use `capstone` and `pefile`; these are not needed merely to read the documentation. |

Versions present when the local regression suite passed:

```text
mitmproxy 11.1.3             mitmproxy-windows 0.11.5
cryptography 44.0.3         h11 0.14.0
hpack 4.1.0                aioquic 1.2.0
zstandard 0.23.0           numpy 2.3.5
Pillow 12.0.0              DracoPy 2.2.0
psutil 7.0.0
```

This is an environment snapshot, not a complete lockfile. In particular, the project imports mitmproxy internals, so the broad `>=10.0` requirement does not establish compatibility with every later release.

Example installation in a separate environment, after obtaining the required source dependencies:

```powershell
Set-Location -LiteralPath 'C:\Projects\XmodzProxy'
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-headshots.txt
python -m pip install aioquic==1.2.0 zstandard==0.23.0 psutil==7.0.0
```

Replace the example folder with the actual location. Activation is subject to the PC's existing PowerShell policy; do not change security policy just to copy these commands. The launch scripts resolve `python` from the current environment.

## Paths that must be adapted

Several launchers hardcode this workstation's player directory:

```text
C:\Users\User\AppData\Local\Fishstrap\Versions\version-2c6fd5e09aaf4cfa
```

Inspect `$versionDir` in:

- `start_currency_edit.ps1`
- `launch_keylog_test.ps1`
- `start_purchase_capture.ps1`
- `start_cosmetic_preview_player.ps1`

Also review the version-specific `PLAYER` constant in `roblox_webview_processes.py` if using the embedded-browser preview. It must identify the intended installed Player before its WebView descendants can be selected.

On another PC, use that PC's actual installed `RobloxPlayerBeta.exe` directory. A Roblox update can change the directory and protocol behavior. No automatic version compatibility guarantee exists.

Two research source trees are expected at these relative locations:

```text
diagnostics/udp-research/modern-decoder/src/
diagnostics/udp-research/decoder/python/
```

The first provides imports such as `core.state` and `packets.value_decoder`; the second provides `rbxraknet`. They are not replaced by installing the two root requirements files. Preserve source provenance and license obligations; do not copy their private session-key files or entire working directories. See [SHARING.md](SHARING.md).

## Choose a mode deliberately

Run commands from the project directory. PowerShell uses `Set-Location`; CMD's `cd /d` syntax is not valid here.

### Normal Roblox, without this project's interception

After completing the stop checks below, launch the actual installed executable directly:

```powershell
$playerPath = 'C:\Path\To\Installed\RobloxPlayerBeta.exe'
Start-Process -FilePath $playerPath -ArgumentList '--app'
```

This is different from `launch_keylog_test.ps1`, which adds session-key logging and can add embedded-browser diagnostic flags.

### Observe the real avatar flow

```powershell
.\start_currency_edit.ps1 -ObserveAvatar -CaptureGameUdp
```

This launcher restarts the selected Player and starts a relay that observes real avatar responses. It does not enable local purchase/inventory or in-game appearance editing. Game capture is bounded but still produces private diagnostic data. Do not combine `-ObserveAvatar` with simulation switches.

### Currency display preview

```powershell
.\start_currency_edit.ps1 -Balance 1337
```

This enables the local response editor. It changes a supported currency display response, not the server balance. It does not by itself enable the full simulated inventory.

### Local inventory and purchase simulation

```powershell
.\start_currency_edit.ps1 -SimulateInventory
```

In the Python entry point, inventory simulation also enables purchase simulation and editing. Recognized purchase mutations are blocked and answered locally. This is a testing mode, not a way to buy or own items. Unknown routes are not guaranteed to be simulated; do not treat this mode as a blanket protection against real purchases.

### Experimental in-game appearance path

```powershell
.\start_currency_edit.ps1 -LocalGameSkins
```

This switch enables game capture, avatar asset capture, simulated inventory, and the automatic appearance watcher. See [coverage limitations](AVATAR_SUPPORT.md) before using it. Full body replacement is not implemented, and connection stability is not guaranteed.

### Genuine purchase capture

`start_purchase_capture.ps1` is an observation tool: it forwards genuine purchase traffic and records responses. It does **not** fake purchases or protect against real charges. Do not use it as a safe purchase-simulation launcher.

`start_cosmetic_preview_player.ps1` is a specialized existing-relay launcher. It expects the relay to be running, the Player to be closed, and a non-elevated PowerShell host. It is not a standalone replacement for the main launcher.

## Stop and return to normal

```powershell
.\stop_currency_edit.ps1
```

The current stop script stops the known relay and watcher using PID files and command-line checks. It does **not** close every possible legacy proxy, stop Roblox, unload every driver, or undo old CA-file changes.

Close the diagnostic Player and reopen normally. Verify current processes, Windows proxy settings, and driver state using [TROUBLESHOOTING.md](TROUBLESHOOTING.md). Do not rely on a stale `.pid` file as evidence that a proxy is running.

