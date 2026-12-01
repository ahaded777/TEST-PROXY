# XMODZ local desktop guide

## Start

From the project folder, run `start_xmodz.ps1`, or launch `xmodz_desktop.py` with the project's Python environment. The app requires Windows and Python with Tkinter. The launcher uses `.venv\Scripts\python.exe` when present and otherwise uses `python` from `PATH`.

The launch helpers discover Roblox/Fishstrap Player versions automatically. If you have multiple installs, set `XMODZ_ROBLOX_PLAYER` to the intended executable or version folder before launching. Open Roblox normally and sign in before using profile-scoped features. XMODZ reads locally observed account and avatar data from `diagnostics/local-inventory.json`. If no account appears, start the local preview relay from Settings and follow its prompts, then reopen the app or refresh the page.

## Use the local workspace

- **Dashboard:** see the locally observed profile, local preview balance, equipped asset count, saved outfits, relay process status, and recent simulated transactions.
- **Avatar Studio:** equip a cached asset, remove a selected equipped asset, choose R6 or R15, set one RGB body color, import/export a versioned avatar JSON file, or export a Roblox Studio NPC preview place. The JSON file contains only the avatar model, not account IDs, balances, or purchase records. The Studio place builds one guarded NPC using the selected rig. Open it in Studio and press Play; inspect the Output window for the structured test summary. Restricted assets may fail to load and are reported. The place does not modify the local Roblox Player or send avatar writes. These edits update local preview state only.
- **Marketplace:** search cached metadata or load public catalog details by asset ID. Select an item and open its local item page. Click its blue price button, review the thumbnail/name/price/balance confirmation, then choose **Buy Now** or **Cancel**. Purchases commit the wallet, inventory and history together; **Equip Now** updates the local outfit board and avatar model. See [Local purchase workflow](LOCAL_PURCHASE_WORKFLOW.md) for verification and rendering limits.

  Paste a Roblox catalog/bundle item link into **Roblox item ID / link** and choose **Open item locally** to open the matching item directly. **Link spending wallet to display** makes supported balance displays follow the local wallet after purchases. The official Roblox purchase button remains separate and requires real Robux.
- **Inventory:** review local purchase records and equip or remove supported assets.
- **Outfits:** save, restore, rename, and delete local avatar snapshots.
- **Animations:** browse locally purchased animation assets, equip supported animation categories in the local model, and assign purchased EmoteAnimation assets to local slots. Desktop animation playback is not implemented.
- **Custom Robux Display:** enable the display toggle, enter a whole amount from 0 through 2,000,000,000, and press **Apply**. **Start display relay** starts the existing balance-only relay and restarts the selected Player. Reopen the Roblox balance view after applying a change. **Reset to original display** or turning the toggle off restores genuine balance responses on the next read. This setting is separate from the inventory simulator's spending balance. **Refresh status** shows the latest response evidence, not proof of rendered UI. See [Custom Robux Display](CUSTOM_ROBUX_DISPLAY.md) for supported routes and verification limits.
- **Settings:** set a local simulated balance, select or auto-detect the Roblox Player installation, start or stop the existing preview helper, and enable the optional cached headshot renderer. The renderer affects the intercepted client only; it does not update the Roblox account thumbnail. The selected Player path is stored in `%LOCALAPPDATA%\XMODZ\settings.json` and passed only to local launch helpers.
- **Logs & Diagnostics:** review a live relay PID identity check and filtered relay status lines. A missing PID record does not by itself prove the process is stopped. Raw captures, session keys, and full account traffic are not displayed.

All purchase prompts clearly identify local simulation. Simulated balance, purchase history, and outfit edits are local project data; they do not charge Robux, grant Roblox ownership, or save avatar changes to Roblox.

## Data and troubleshooting

The app stores state in `diagnostics/local-inventory.json` and other diagnostics files. Back up the project before manually editing these files. Do not share `diagnostics`, `captures`, or `decoded_responses` without reviewing them for account data and session secrets.

If the catalog is empty, the project may not have observed item metadata yet. Use the Marketplace's public detail lookup by item ID, then search the cached catalog. If a purchase simulation is disabled, the cached item has no usable price or the local preview balance is insufficient. A local profile feature requires an authenticated account observed by the relay.

For startup, certificates, and relay modes, follow [SETUP.md](SETUP.md). Current feature boundaries are in [COMPATIBILITY.md](COMPATIBILITY.md).
