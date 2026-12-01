# Troubleshooting and returning to normal Roblox

Keep the observation mode, local simulation, and normal Roblox session separate when testing. Change one thing at a time, and record whether the symptom is low FPS, delayed server actions, asset loading, or a disconnect.

## Check whether a project proxy is actually running

Run these read-only checks in PowerShell:

```powershell
Get-CimInstance Win32_Process |
    Where-Object {
        $_.Name -match '^python|^mitmdump|^mitmproxy' -and
        $_.CommandLine -match 'roblox_proxy\.py|session_currency_proxy\.py|auto_game_skins\.py'
    } |
    Select-Object ProcessId, Name, CommandLine

Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' |
    Select-Object ProxyEnable, ProxyServer, AutoConfigURL

netsh winhttp show proxy

Get-CimInstance Win32_SystemDriver |
    Where-Object { $_.Name -match '^WinDivert' } |
    Select-Object Name, State, PathName
```

For a normal direct setup, the user proxy is disabled, no proxy configuration URL is active, and WinHTTP reports direct access. Corporate or intentionally configured proxies are a different case; do not overwrite them without understanding the existing configuration.

The current session relay uses process redirection. Therefore, **disabled Windows proxy settings alone do not prove that interception is off**. Check the actual processes and driver too. Conversely, old `.pid`, `.keys`, or capture files on disk do not mean a proxy is active.

Stop known project helpers with:

```powershell
.\stop_currency_edit.ps1
```

If another legacy project process remains, inspect its current executable and command line before stopping its specific PID. Never kill every Python process or every process whose name contains “proxy.” Windows has unrelated system components with that word in their names.

## A leftover WinDivert driver

In one cleanup session, the project processes were absent but the mitmproxy Windows WinDivert driver remained loaded. It was stopped successfully, and a later check found no WinDivert service/driver entry.

If it happens again, first verify the driver path belongs to this project's mitmproxy installation and that no other application needs it. An appropriately authorized shell can then stop that specific driver:

```powershell
sc.exe stop WinDivert
```

Recheck state afterward. Do not delete driver files or disable unrelated adapter bindings as a generic lag fix. Stopping the driver does not prove it was the cause of a particular freeze.

## Lag with no proxy running

Players freezing and delayed actions differ from low FPS. A short connectivity test can help distinguish local router delays from internet-path behavior:

```powershell
# Replace this with the actual default gateway from Get-NetIPConfiguration.
ping -n 20 -w 1000 192.168.1.1
ping -n 20 -w 1000 1.1.1.1
```

Public ICMP ping is not a measurement of Roblox's game datagrams. A server that does not answer ping is not thereby proven unreachable. A loss-free public ping run also does not establish that a particular game server or script is healthy.

Historical cleanup checks saw timeouts in one short public test and no loss in subsequent tests. They did not prove that stopping the driver fixed the user's in-game freezes. In a later live check, Roblox had a loopback connection to another local application; that was separate from this project and was not established as the cause of lag. Do not close unrelated applications or blame them solely because they have a local listener.

For a useful comparison, test a normal client session without project helpers or other deliberately attached development tools, and compare the same symptom across experiences. Keep network problems separate from CPU/GPU/memory pressure and game-specific script errors.

## “Failed to download or apply critical settings”

Earlier conventional CA-based interception produced this error. Confirm which proxy generation is running. Repeated `[TLS ATTEMPT]` messages alone do not prove successful TLS decryption or a valid HTTP response. Stop interception and establish that normal Roblox can load before attempting a diagnostic mode again.

The current relay does not require the legacy script's CA append behavior. Old CA-file changes are a separate artifact: the stop script does not undo them. Use a known original file or an official installation repair if restoring application files; do not blindly overwrite an unknown certificate bundle.

## Error 260 or a disconnect after a local appearance change

Disable the experimental in-game path and compare an unedited session. Prior malformed property ordering and classic-clothing updates caused disconnects; the existence of later fixes does not establish all serializers are safe. Keep the session report, exact selected categories, and error time local for investigation. Do not repeatedly enable an unverified body/property mutation just because an accessory worked.

## Marketplace purchase fails or says not charged

The dialog in the supplied screenshot says the account was not charged. Check Roblox purchase history before retrying. If the XMODZ relay is running with `-SimulateInventory` or `-SimulatePurchases`, it deliberately blocks purchase mutations and returns a local simulation result; that mode cannot make a real purchase or grant Roblox ownership. Stop the project mode with `./stop_currency_edit.ps1`, verify the relay is stopped using the checks above, then open Roblox normally to make a genuine purchase. If the same message appears with the project relay stopped, the dialog does not identify the cause; follow its retry-later prompt or Roblox Support.

## Blank or stale appearance

Avatar edits in the XMODZ desktop app are local preview data. They do not change the Roblox account avatar or its public thumbnail. The optional local headshot renderer can replace thumbnails inside the intercepted client when it is enabled and the required model resources are cached; it does not update Roblox's server-generated profile image.

| Symptom | Checks |
| --- | --- |
| Original body with new accessories | Full local body replacement is not implemented; inspect the coverage report rather than assuming an equip request was lost. |
| Missing item in local inventory | Check active account, asset metadata/category, bundle expansion, and whether the purchase route was actually simulated. |
| Blank saved-outfit thumbnail | Check for a valid source-outfit thumbnail mapping; no universal local outfit thumbnail renderer exists. |
| Headshot remains old | Inspect `diagnostics/headshot-render/status.json`, missing resources, fingerprint, and whether a new image request occurred. |
| Watcher says `sent`, appearance still wrong | `sent` is transport evidence only. Inspect unsupported assets and verify the actual frame. |

Useful local logs are `session-relay.stdout.log`, `session-relay.stderr.log`, `game-skins-watcher.stdout.log`, and the relevant per-session reports under `diagnostics/game-udp`. They can contain private information; do not upload them without review.

