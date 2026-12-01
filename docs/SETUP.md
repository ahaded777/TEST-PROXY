# Setup and commands

These instructions describe the current scripts. They do not claim that an untested friend's PC will work without changes. Read [the sharing checklist](SHARING.md) first.

## Platform and dependencies

The observed environment is Windows with PowerShell 5.1 and Python **3.12.10**. The main interception path uses mitmproxy's Windows local redirector and its driver. Python's standard library alone is insufficient.

The root files support basic and headshot-focused use; `requirements-windows.txt` records the observed Windows development baseline:

| File or component | Dependencies |
| --- | --- |
| `requirements.txt` | Broad `mitmproxy>=10.0` constraint for existing installations. |
| `requirements-headshots.txt` | NumPy, Pillow, `DracoPy==2.2.0` |
| `requirements-windows.txt` | Pins the observed relay, Windows redirector, headshot, game transport, and process-monitoring dependencies. |
| Optional binary-inspection utilities | Some use `capstone` and `pefile`; these are not needed merely to read the documentation. |

Versions present when the local regression suite passed:

```text
mitmproxy 11.1.3             mitmproxy-windows 0.11.5
cryptography 44.0.3         h11 0.14.0
hpack 4.1.0                aioquic 1.2.0
zstandard 0.23.0           numpy 2.5.5
Pillow 13.0.0              DracoPy 2.2.0
psutil 7.0.0
```

The Windows manifest pins the direct dependencies used in this workspace; it does not lock every transitive package. In particular, the project imports mitmproxy internals, and compatibility with other mitmproxy releases is not established.

Example installation in a separate environment, after obtaining the required source dependencies:

```powershell
Set-Location -LiteralPath 'C:\Projects\XmodzProxy'
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-windows.txt
```

This manifest records the versions used for local verification; it has not yet been validated by a clean-machine installation. Optional binary-inspection tools such as `capstone` and `pefile` are intentionally not part of the baseline.

The current desktop and relay use the project `diagnostics` directory in source mode. Frozen builds use `%LOCALAPPDATA%\XMODZ\diagnostics`; `xmodz_paths.py` copies selected local settings and avatar caches without deleting the old files or copying session keys/captures. This path resolver is implemented, but a packaged build has not yet been produced or clean-install verified.

Replace the example folder with the actual location. Activation is subject to the PC's existing PowerShell policy; do not change security policy just to copy these commands. The launch scripts resolve `python` from the current environment.

## Roblox Player discovery

The operational launchers use `resolve_roblox_player.ps1` to search the standard Roblox and Fishstrap `Versions` folders and select the most recently modified `RobloxPlayerBeta.exe`. The WebView process scope and soak monitor use the matching Python resolver in `roblox_webview_processes.py`.

If more than one Player installation is present, choose the intended executable explicitly before launching XMODZ:

```powershell
$env:XMODZ_ROBLOX_PLAYER = 'C:\Path\To\RobloxPlayerBeta.exe'
```

You may also set this variable to the installation's version directory. The launcher validates the selected executable. A Roblox update can still change protocol behavior; path discovery does not guarantee version compatibility.

The decoder-dependent tests and a few research tools use two separate source trees. They are not installed by `requirements-windows.txt`. On this workstation they are under `New folder/udp-research`:

```text
New folder/udp-research/modern-decoder/src/
New folder/udp-research/decoder/python/
```

Run the suite from PowerShell with `./run_tests.ps1`. It uses `.venv` when present, finds these source trees in the workspace, and adds them to `PYTHONPATH` for that run. If the trees live elsewhere, set `XMODZ_DECODER_ROOT` or pass `-DecoderRoot`; the value must be their parent folder containing both subfolders. The first tree provides imports such as `core.state` and `packets.value_decoder`; the second provides `rbxraknet`. Preserve source provenance and license obligations; do not copy their private session-key files or entire working directories. See [SHARING.md](SHARING.md).

## Launch the XMODZ desktop app

After setting up the project environment, run the local-first desktop shell:

```powershell
.\start_xmodz.ps1
```

The launcher uses the project `.venv` when available, otherwise it uses `python` from `PATH`. It opens `xmodz_desktop.py`; it does not start Roblox or the interception relay automatically. Start/stop the existing preview helper from the app's Settings page only when you intend to use that mode. The app's purchases and avatar edits are local simulations.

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

