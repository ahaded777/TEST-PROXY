# Custom Robux Display

Open XMODZ with `start_xmodz.ps1`, select **Custom Robux Display**, enable the toggle, enter an amount (for example `100000`), and press **Apply**. Use **Start display relay** if the current relay predates this feature or is stopped. The helper restarts the selected Roblox Player. Refresh the Roblox view to request its balance again; if the native client keeps its cached number, restart the Player. Reopening the navigation menu alone did not invalidate its cache during the live check. Press **Refresh status** to inspect the latest response diagnostic.

Turn the toggle off or press **Reset to original display** to stop substituting balances. Reset retains the configured amount for later reuse. Genuine new upstream responses are used; an old captured balance is never replayed. Already rendered Roblox UI can remain cached until refreshed. The relay cannot push updates into native UI state.

Amounts must be decimal whole numbers from 0 through 2,000,000,000. Negative, fractional, exponential, boolean, separator-containing, and malformed values are rejected without replacing the saved setting. Missing or invalid configuration disables rewriting.

For a spendable **local** balance, enable **Show local spending wallet**. In this mode, supported display reads follow the same wallet deducted by XMODZ local item purchases. Marketplace's **Link spending wallet to display** can initialize an empty local wallet from the saved amount once per observed profile. It never replenishes an already initialized wallet automatically. Fixed-number display mode remains available. Neither mode supplies real Robux to the official purchase button; use the XMODZ-controlled item viewer for local transactions.

## Supported data and account scope

The implementation uses the project's existing client-emitted TLS session-key relay. It changes successful **GET** responses only on `economy.roblox.com`:

| Observed route | Response field | Scope |
| --- | --- | --- |
| `/v1/users/{id}/currency` | top-level integer `robux` | Only after a live authenticated account response identifies the same user |
| `/v1/user/currency` | top-level integer `robux` | Current authenticated account implied by this route |

Repeated leading slashes, trailing slash, and query strings are supported. Existing captures and the current session logs contain these routes with bodies such as `{"robux":0}`. Account identification observes the `id` field from successful `users.roblox.com/v1/users/authenticated` or `/v1/users/authenticated/app-launch-info` reads. Until identity arrives, numeric-user balance reads pass through. Other users' numeric balance reads pass through.

Both HTTP/1.1 and HTTP/2 paths call the same controller. It reloads configuration for every supported response, so existing connections see saved changes. Encoding is preserved and content length is updated. Changed balance responses use `cache-control: no-store`. Only the top-level `robux` field changes: nested fields, prices, item data, and response structure are preserved. Invalid JSON, missing or noninteger balances, unsupported encoding, failed upstream responses, other routes, and all non-GET methods keep their original body bytes. Observation mode never edits responses.

No purchases, transactions, ownership, authentication restrictions, certificate checks, or server balances are modified by this feature. The separate pre-existing inventory/purchase simulator is not enabled by **Start display relay**. Its spending balance no longer controls the custom display.

## Persistence and evidence

State is stored in `diagnostics/local-robux-display.json`, using the shared `XMODZ_DIAGNOSTICS_DIR` override or packaged application diagnostics path when configured. The desktop service and relay use that same path. Packaged legacy-state migration includes this file. Saves use atomic replacement.

`diagnostics/robux-display/` stores the latest original body bytes per supported route in `user-original.bin` and `current-user-original.bin`, decoded comparison metadata in corresponding JSON files, and `status.json` describing the most recent response decision. No request cookies or authorization headers are copied into these new comparison files. They still contain private account-associated diagnostics: review before sharing.

The log prefix is `[ROBUX DISPLAY]`. A response rewrite or a status file is **not** evidence that Roblox rendered the new amount. The status deliberately reports `clientRenderingVerified: false`; any manual visual verification is recorded separately.

CLI: `start_currency_edit.ps1 -Balance 100000` explicitly enables and persists that display setting. Omitting `-Balance` uses saved settings, including a disabled setting. `session_currency_proxy.py --edit --balance 100000` has equivalent configuration behavior. The older `roblox_proxy.py --fake-robux` remains a separate legacy tool; desktop controls target the session-key relay.

## Interface limits

Native Roblox navigation/menu and marketplace views are supported only insofar as they consume these observed reads. Other account/profile widgets, embedded WebViews, cached models, transaction-history data, and future endpoints may use different sources. This feature does not broaden interception to WebView API traffic or invent undocumented response shapes. No standalone HTML page is substituted to claim client integration. The existing optional Robux page HTML replacement remains separate and is not used as evidence for this feature.

## Automated verification

`test_custom_robux_display.py` separates 19 unit/state tests from 5 mock HTTP transport tests. They cover 1000, 100000, 1000000, updates, disabling, reset, invalid inputs, absent and unexpected fields, both balance sources, authenticated-account scope, byte preservation, gzip, content lengths/cache headers, price preservation, atomic failures, a fresh Python process reading persisted state, and shared controller behavior across hosts and existing connections.

`test_xmodz_desktop.py` builds every page and exercises the actual Apply, invalid-input, and Reset handlers with dialogs mocked. These are desktop component tests, not Roblox integration tests. Run the feature checks with `.venv\Scripts\python.exe -m unittest test_custom_robux_display test_xmodz_desktop -v` and the full repository suite with `run_tests.ps1`.

## Live client verification — 1 December 2026

The installed Roblox Player's actual navigation drawer initially displayed **0**. With the new relay and display setting enabled at **100000**, a genuine balance read returned an original `{"robux":0}` body, and the actual drawer rendered **100,000** beside the Robux icon and **Buy Robux** button. Roblox applies its own thousands separator. The unedited screenshot is `diagnostics/robux-display/roblox-menu-100000.jpg`.

This proves that navigation drawer on this installation. It does not establish every top-bar, profile, marketplace, or embedded WebView widget. The two supported data sources share one setting in mock transport checks; rendered coverage must be established separately for each view.

The Windows launcher started the relay, then the system's signing policy blocked the existing unsigned `launch_keylog_test.ps1` helper. The installed Player executable was launched directly using the existing relay's `SSLKEYLOGFILE` environment to complete this check. No Windows policy or Roblox certificate checks were changed.

Full regression run: **220 tests, 21 skips, zero failures/errors** (`diagnostics/custom-robux-test-suite.log`). Feature plus desktop checks: **26 tests, zero failures/errors** (`diagnostics/custom-robux-feature-tests.log`). The existing hard-link migration test was blocked by the shell sandbox; the full suite passed when run with approved host access.

Changing the setting to **500000** was also observed in a genuine balance response handled by the running relay. That changed value was not visually confirmed. The saved configuration was restored to enabled at **100000** after the check. Restart the Player if its current cached UI differs. The desktop was opened for inspection, but computer use refused to control the Python app; its controls were verified through the automated Tk component tests rather than a desktop screenshot.

## Files changed

| Existing file modified | Change |
| --- | --- |
| `session_currency_proxy.py` | Shared controller in both HTTP paths; live identity observation; saved display settings; remove broad field rewriting and inventory-dependent display helper |
| `roblox_proxy.py` | Harden legacy override to successful GET reads with an existing valid balance field |
| `xmodz_services.py` | Persistent display configuration, reset and diagnostic status service methods |
| `xmodz_desktop.py` | Dedicated display page, Enable, amount, Apply, Reset, status, and display-only relay launcher |
| `start_currency_edit.ps1` | Preserve saved settings when no explicit balance is supplied, including across the elevated relay launch |
| `xmodz_paths.py` | Include display configuration in packaged legacy-state migration |
| `test_xmodz_desktop.py` | Exercise actual display control handlers and include the page in the page-build check |
| `README.md` | Link to feature instructions |
| `docs/USER_GUIDE.md` | Explain desktop usage and separate spending/display settings |

New source/documentation files: `local_robux_display.py`, `test_custom_robux_display.py`, and `docs/CUSTOM_ROBUX_DISPLAY.md`.

Local verification artifacts include `diagnostics/local-robux-display.json`, `diagnostics/robux-display/user-original.bin`, `diagnostics/robux-display/user-original.json`, `diagnostics/robux-display/status.json`, `diagnostics/robux-display/roblox-menu-100000.jpg`, `diagnostics/custom-robux-feature-tests.log`, and `diagnostics/custom-robux-test-suite.log`. Existing relay PID/log files and currency capture files were refreshed during the live check.
