# Local item purchase workflow

The **XMODZ-controlled item viewer** has its own local transaction engine. The merged repository also retains a separate, opt-in **native local simulation**: it blocks outgoing purchase mutations and supplies responses marked `x-local-simulation: true` and `simulation: true`. Those responses are local fixtures, not genuine Roblox purchase receipts. Neither mode grants account ownership or real Robux.

## Native local simulation on Windows

Normal inventory/purchase mode leaves optional model collection disabled. Model/resource collection is enabled for explicitly requested capture, headshot rendering, classic-clothing preview, or local game skins. Ordinary thumbnail connections bypass the custom response parser while headshots are disabled. Optional model collection caches unchanged selection/model/resource inputs, and repeated identical catalog/avatar reads no longer rewrite the inventory. These changes reduce local processing and duplicate asset reads; they do not establish a network ping or frame-rate improvement.

Run `start_local_preview.ps1`, or choose **Settings → Start local preview**. This starts the existing inventory/purchase simulation rather than the display-only relay. The relay links the spending wallet to the supported balance responses. An empty, previously uninitialized wallet can start from the configured display amount; restarting does not refill an initialized wallet. An explicit `-Balance` on the underlying currency launcher sets the available local amount exactly, without charging old history again.

The startup log must show `mock_purchases=True` and `local_inventory=True`. After a successful authenticated account response from the current session, `[LOCAL WALLET READY]` confirms `balance_source=wallet`. Cached account evidence alone cannot initialize or spend the wallet. Until fresh authentication, local purchases return `LocalAccountNotReady`. A log with `mock_purchases=False` means the native Buy action still reaches Roblox's real purchase system; a cosmetic 100K display does not fund it. The standalone `start_currency_edit.ps1` remains display-only unless simulation flags are supplied.

This restores the repository's interception-based simulation, not a supported Roblox purchase-button API. It does not satisfy a requirement to avoid locally substituted purchase responses. Live verification on 1 December 2026 confirmed Black Beard (asset `100712260187350`, price 44): the native confirmation opened, Buy recorded one local purchase, the wallet changed from 100,000 to 99,956, and Wear item after purchase saved the item locally and rendered the beard. Logs confirmed that the purchase POST and avatar PATCH were replaced before forwarding. After restarting both relay and Player, the wallet remained 99,956 with exactly one purchase, and the native home avatar still wore the beard. This verifies that specific item and client session, not every catalog type or game.

## Use it

1. Restart XMODZ to load the updated desktop code. Restart any older relay/desktop instances before sharing the same state file so every writer uses the new coordination rules.
2. In **Settings**, set **Simulated balance** to the available local spending amount, for example `10000`. Saving this value sets the available amount exactly; it does not charge purchase history again. To display this same spending wallet, select **Link spending wallet to display** in Marketplace. The first link can initialize an empty wallet from the saved custom display amount. It does not refill an initialized wallet when the balance reaches zero.
3. Open **Marketplace**. Search cached catalog records, or paste a Roblox catalog/bundle link or asset ID and select **Open item locally**. The item viewer opens directly after its public details load.
4. Select a record and press **Open item page / Buy locally**, or double-click its row.
5. The item viewer shows its name, asset/bundle ID, category, public thumbnail, local balance, and a blue price button. Prices come from the cached catalog details used by this viewer. Refresh public catalog details in Marketplace when a fresh catalog price is needed.
6. Click the blue price button to review the confirmation thumbnail, item name, price, current balance, and projected remaining balance. **Cancel** leaves the wallet and inventory unchanged.
7. Press **Buy Now**. The progress indicator runs while the transaction saves; repeated clicks are disabled. A successful local purchase updates the balance, inventory, and purchase history.
8. Press **Equip Now** or **Equip locally**. The persistent avatar model and the viewer's equipped outfit board update. Purchased animations/emotes appear in **Animations**; supported emotes can be assigned to local slots.
9. Reopen XMODZ. The wallet, items, history, and equipped model remain saved in `diagnostics/local-inventory.json` (or the configured diagnostics directory).

A local profile needs an already observed authenticated user ID. The engine never invents an account, logs in, or queries Roblox ownership. If no account has been observed, the existing **observation-only** `start_currency_edit.ps1 -ObserveAvatar` mode can observe legitimate signed-in account traffic without editing it. The new purchase viewer does not require a running purchase simulator.

The public thumbnail cache was checked against Roblox's [official thumbnail API schema](https://prod.docsiteassets.roblox.com/assets/en-us/cloud/legacy/thumbnails/v1.json). Thumbnail reads use public GET requests without account credentials. The transaction engine itself performs no network requests. Missing thumbnails are reported as unavailable rather than replaced with a fabricated item image. A live public thumbnail read for cached 44-Robux asset `84238737514838` returned a valid 420 × 420 image during verification; that is not a claim about its future catalog price.

## Transaction behavior

Confirmation takes a snapshot of the item and price. Commit reloads the latest state while holding a reentrant thread lock and an interprocess file lock. It checks the account, supported item/category, current price and metadata, existing local ownership, and current funds again. Changed items/prices require a new confirmation. Insufficient funds and already-owned items receive explicit notifications. Zero-price items are supported; unknown, negative, fractional, boolean, and malformed prices are rejected.

Wallet, immutable item snapshot, transaction ID, local inventory entry, timestamp, and balance before/after are committed in one atomic file replacement. Bundle components are included in that same save with one parent charge and no duplicate component grants. A save failure preserves the previous disk state; the service reloads it before reporting failure. Retrying a committed confirmation returns the same transaction receipt. Distinct confirmations for the same locally owned item cannot debit twice, including across processes.

An older metadata observer can merge a nonconflicting metadata change without erasing the newly committed wallet/history. Conflicting stale edits fail rather than overwrite state. The existing legacy purchase recorder reloads state under the same lock before spending. These coordination rules require all active writers to have loaded the updated code.

The transaction log prefix is `[XMODZ LOCAL PURCHASE]`. New history entries carry `simulation: true` and `origin: XMODZ-local-item-viewer`. They are local XMODZ receipts, not Roblox server confirmations or server ownership claims.

## Appearance and animation scope

The item viewer displays a clearly labeled **2D equipped outfit board** made from item thumbnails. It is not a 3D mannequin or a claim that Roblox Player has rendered the outfit. Equipping updates the existing canonical local avatar model; mutually exclusive clothing/body/animation slots are replaced while compatible items remain equipped. The board shows the latest twelve equipped items; Avatar Studio lists the full model.

Use **Open Avatar Studio → Export Roblox Studio preview** for the existing guarded NPC export and supported body/clothing/accessory rendering workflow. The exported model contains the newly equipped asset IDs and supported description fields. Restricted assets and unsupported categories retain the existing exporter limitations. No live Studio rendering or official-client appearance change was verified in this development session. Desktop animation playback remains unavailable; animation library, model equipment, and emote-slot persistence were verified.

## Verification — 1 December 2026

`test_local_purchase_workflow.py` contains **27 tests**: 23 engine/state checks and 4 real Tk workflow checks. The UI checks invoke actual Tk purchase, Cancel, Buy Now, and Equip Now buttons against real persistent state; confirmation/success/error dialogs and service methods are not mocked. Controlled thumbnail images keep these tests offline. Disk replacement is deliberately faulted in rollback/failure cases.

Verified scenarios include:

- 10,000 → purchase priced 44 → 9,956; one inventory record, one immutable history entry.
- Cancel with identical state-file bytes before/after.
- Insufficient funds, already-owned item, price/ID/category/name changes, and account changes.
- Repeated button presses, repeated confirmation tokens, eight concurrent threads, and four independent processes.
- Atomic bundle rollback and retry following a disk-write failure.
- Preserving unrelated prices and compatible equipment; replacing the previous shirt slot.
- Updated outfit-board asset IDs and exported Studio appearance fields.
- Animation purchase, animation library membership, and saved emote slots.
- A fresh Python process reading the saved wallet, inventory/history, and equipped avatar.
- Stale observer writes preserving a committed purchase; a legacy wallet writer reloading the same centralized balance.

Feature results: **27 passed**, recorded in `diagnostics/local-purchase-feature-tests.log`. Full regression results: **247 tests run, 21 skipped, zero failures/errors**, recorded in `diagnostics/local-purchase-full-tests.log`. These are local engine/UI tests, not official Roblox button integration tests.

## Files

New: `local_purchase.py` (transaction engine), `local_state_lock.py` (process/thread coordination), `local_item_media.py` (public thumbnail cache), `xmodz_item_viewer.py` (item page and confirmation/progress/result UI), `test_local_purchase_workflow.py`, and this guide.

Modified: `local_inventory.py` (safe shared persistence), `xmodz_services.py` (purchase/equip/library services and exact spending-wallet updates), `xmodz_desktop.py` (item viewer entry, inventory categories, purchased animation library), `docs/USER_GUIDE.md`, and `README.md`.

`session_currency_proxy.py` and `roblox_proxy.py` were inspected, and were not changed for this purchase feature. No purchase request was made against Roblox during verification. Tests use isolated local inventories; the user's wallet and purchase history were not reset or charged for acceptance testing.

## Displayed 100,000 but purchase fails — follow-up fix

The Roblox error in the reported screenshot came from its official purchase UI. At diagnosis, the configured cosmetic display was 100,000 while the separate local spending wallet was 0. The selected item was confirmed using a public Roblox catalog detail read: **Terrifying Art Designer's Clown Head**, asset `100078862688638`, Hat, displayed price 90. No real purchase was submitted by this fix.

The new optional `source: wallet` setting makes supported balance reads use `previewBalance` from the same atomic inventory file used by the purchase engine. **Custom Robux Display → Show local spending wallet** selects this mode; **Apply** sets the available wallet amount exactly. Disabling the display preserves the local wallet and returns genuine response bodies. Missing/corrupt wallets and mismatched accounts fail closed rather than fall back to a stale fixed number.

The relay now saves only the observed authenticated account ID and relay PID in `diagnostics/robux-display/account.json`; request credentials and full account responses are not written to that file. Linking selects that legitimately observed local profile. Initialization is recorded per profile and cannot refill the wallet automatically after spending.

In display-only mode, the official Roblox Buy button continues to use real Roblox payment and ownership systems. Native simulation must be explicitly enabled as described above to block those mutations. The XMODZ item viewer updates its balance immediately; cached native Roblox UI needs a fresh supported read, potentially a Player restart.

The native wallet regression test exercises the actual HTTP/2 parser using an isolated inventory: a 44-price item changes 100,000 to 99,956, a repeated request does not debit again, both supported balance routes use 99,956 while preserving prices, and a fresh relay retains that wallet and history. It verifies that only a harmless GET leaves the purchase parser and that the purchase body and authorization are removed. This is a local protocol test, not a live Roblox purchase.

Current regression result: **383 tests run, 28 skipped, zero failures/errors** (`diagnostics/native-purchase-verification.log`). Native evidence is retained privately under `diagnostics/native-preview-proof/`. The native Robux page header visibly showed **Balance: 99,956 Robux** after restarting both relay and Player; its screenshot is `balance-99956-after-restart.png`. The Marketplace pill abbreviates large balances as `100K`; it can therefore remain visually unchanged after a small debit even though the supported currency response and wallet both contain 99,956. Embedded billing widgets can retain their genuine account balance; they are outside the two supported currency response routes.

Regression checks in `test_wallet_display_link.py` cover a real Tk 90-price Buy Now flow (**100,000 → 99,910**), both supported balance response sources, unchanged item prices, cancellation/rollback, account selection, invalid wallets, reset, restart persistence, non-refilling initialization, and public GET-only catalog/bundle link loading. Latest full suite: **263 tests run, 21 skipped, zero failures/errors** (`diagnostics/wallet-link-full-tests.log`). No purchase was performed against the user's local wallet as part of the test suite.
