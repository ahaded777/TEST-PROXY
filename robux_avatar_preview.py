"""Test menu for a display balance and avatar asset selection."""
from __future__ import annotations

import json
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from local_inventory import ASSET_NAMES, LocalInventory


ROOT = Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
INVENTORY_PATH = _data_root() / "local-inventory.json"
START_SCRIPT = ROOT / "start_currency_edit.ps1"
STOP_SCRIPT = ROOT / "stop_currency_edit.ps1"
TYPE_HELP = ", ".join(f"{type_id} {name}" for type_id, name in sorted(ASSET_NAMES.items()))


class TestMenu(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Robux & Avatar Preview")
        self.geometry("720x900")
        self.minsize(640, 820)
        self.configure(bg="#111827")
        self._build()
        self._refresh_account_status()

    def _build(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#111827")
        style.configure("TLabel", background="#111827", foreground="#e5e7eb", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 19, "bold"), foreground="#ffffff")
        style.configure("Hint.TLabel", foreground="#9ca3af", font=("Segoe UI", 9))
        style.configure("TButton", font=("Segoe UI", 10, "bold"), padding=8)
        style.configure("TCheckbutton", background="#111827", foreground="#e5e7eb")

        outer = ttk.Frame(self, padding=20)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Robux & Avatar Preview", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            text="Set a display balance and choose asset IDs for the avatar preview.",
            style="Hint.TLabel",
        ).pack(anchor="w", pady=(4, 10))

        self.account_label = ttk.Label(outer, text="Account: waiting for authenticated Roblox traffic")
        self.account_label.pack(anchor="w", pady=(0, 14))

        balance_row = ttk.Frame(outer)
        balance_row.pack(fill="x", pady=(0, 12))
        ttk.Label(balance_row, text="Preview balance:").pack(side="left")
        self.balance = tk.StringVar(value="1337")
        ttk.Entry(balance_row, textvariable=self.balance, width=18).pack(side="left", padx=10)

        send_panel = tk.Frame(outer, bg="#f4f4f6", padx=14, pady=12, highlightbackground="#d8d9df", highlightthickness=1)
        send_panel.pack(fill="x", pady=(0, 12))
        tk.Label(send_panel, text="Send Robux", bg="#f4f4f6", fg="#202126", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        tk.Label(send_panel, text="TEST SIMULATION — changes these preview values only; no Robux is transferred.", bg="#f4f4f6", fg="#555d6b", font=("Segoe UI", 9)).pack(anchor="w", pady=(3, 10))
        send_fields = tk.Frame(send_panel, bg="#f4f4f6")
        send_fields.pack(fill="x")
        tk.Label(send_fields, text="Recipient", bg="#f4f4f6", fg="#25262b", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(send_fields, text="Amount", bg="#f4f4f6", fg="#25262b", font=("Segoe UI", 9, "bold")).grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.recipient = tk.StringVar()
        self.send_amount = tk.StringVar(value="100")
        tk.Entry(send_fields, textvariable=self.recipient, width=34, relief="solid", bd=1).grid(row=1, column=0, sticky="ew", pady=(3, 0))
        tk.Entry(send_fields, textvariable=self.send_amount, width=12, relief="solid", bd=1).grid(row=1, column=1, sticky="ew", padx=(10, 0), pady=(3, 0))
        send_fields.columnconfigure(0, weight=1)
        send_actions = tk.Frame(send_panel, bg="#f4f4f6")
        send_actions.pack(fill="x", pady=(9, 0))
        self.send_result = tk.StringVar(value="Recipient preview balance: 0")
        tk.Label(send_actions, textvariable=self.send_result, bg="#f4f4f6", fg="#555d6b", font=("Segoe UI", 9)).pack(side="left")
        tk.Button(send_actions, text="Simulate Send", command=self.simulate_send, bg="#335fff", fg="white", activebackground="#244de0", activeforeground="white", relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold")).pack(side="right")
        self._recipient_balances = {}

        color_row = ttk.Frame(outer)
        color_row.pack(fill="x", pady=(0, 12))
        ttk.Label(color_row, text="Body color (RGB hex, optional):").pack(side="left")
        self.body_color = tk.StringVar(value="")
        ttk.Entry(color_row, textvariable=self.body_color, width=18).pack(side="left", padx=10)
        ttk.Label(color_row, text="Example: FFD6B0", style="Hint.TLabel").pack(side="left")

        ttk.Label(outer, text="Skin / avatar assets — one per line: assetID,typeID").pack(anchor="w")
        ttk.Label(outer, text="Example: 123456789,41   (41 = HairAccessory)", style="Hint.TLabel").pack(anchor="w", pady=(2, 6))
        self.assets = tk.Text(
            outer,
            height=10,
            wrap="none",
            bg="#1f2937",
            fg="#f9fafb",
            insertbackground="#ffffff",
            relief="flat",
            font=("Consolas", 10),
        )
        self.assets.pack(fill="both", expand=True)

        self.replace_assets = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            outer,
            text="Replace the current selection with these IDs (unchecked = add to it)",
            variable=self.replace_assets,
        ).pack(anchor="w", pady=9)

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(4, 10))
        ttk.Button(buttons, text="Save avatar selection", command=self.save_assets).pack(side="left")
        ttk.Button(buttons, text="Stop preview / restore", command=self.stop_test).pack(side="left", padx=8)
        ttk.Button(buttons, text="Start preview", command=self.start_test).pack(side="right")

        ttk.Label(outer, text="Supported asset type IDs:", style="Hint.TLabel").pack(anchor="w", pady=(4, 3))
        types_box = tk.Text(outer, height=4, wrap="word", bg="#111827", fg="#9ca3af", relief="flat", font=("Segoe UI", 8))
        types_box.pack(fill="x")
        types_box.insert("1.0", TYPE_HELP)
        types_box.configure(state="disabled")

        ttk.Label(
            outer,
            text="Preview only. It does not grant ownership or edit saved avatars. Body changes are not sent into live games.",
            style="Hint.TLabel",
            wraplength=640,
        ).pack(anchor="w", pady=(12, 0))

    def simulate_send(self):
        try:
            sender_balance = int(self.balance.get().strip())
            amount = int(self.send_amount.get().strip())
            recipient = self.recipient.get().strip()
            if sender_balance < 0 or amount < 1:
                raise ValueError("Enter a balance of zero or more and a positive send amount.")
            if not recipient:
                raise ValueError("Enter a recipient name for the test.")
            if amount > sender_balance:
                raise ValueError("The preview balance is too small for that amount.")
        except ValueError as error:
            messagebox.showerror("Check the test values", str(error))
            return

        self.balance.set(str(sender_balance - amount))
        key = recipient.casefold()
        self._recipient_balances[key] = self._recipient_balances.get(key, 0) + amount
        total = self._recipient_balances[key]
        self.send_result.set(f"{recipient}: {total:,} test Robux received (simulation)")

    def _refresh_account_status(self):
        try:
            data = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
            uid = data.get("activeUserId")
            self.account_label.configure(
                text="Account: ready" if uid else "Account: waiting for Roblox sign-in"
            )
        except (OSError, ValueError):
            self.account_label.configure(text="Account: waiting for authenticated Roblox traffic")

    def _parse_assets(self):
        rows = []
        for line_number, raw in enumerate(self.assets.get("1.0", "end").splitlines(), start=1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = [part.strip() for part in line.split(",")]
            if len(parts) != 2 or not all(part.isdigit() for part in parts):
                raise ValueError(f"Line {line_number}: enter assetID,typeID, for example 123456789,41")
            asset_id, type_id = map(int, parts)
            if asset_id < 1:
                raise ValueError(f"Line {line_number}: asset ID must be positive")
            if type_id not in ASSET_NAMES:
                raise ValueError(f"Line {line_number}: unsupported type ID {type_id}; choose a listed type")
            rows.append({"id": asset_id, "assetType": {"id": type_id, "name": ASSET_NAMES[type_id]}})
        return rows

    def save_assets(self):
        try:
            rows = self._parse_assets()
            color = self.body_color.get().strip().lstrip("#")
            if not rows and not color:
                raise ValueError("Enter an asset ID/type or an RGB body color first.")
            if color and (len(color) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in color)):
                raise ValueError("Body color must be six hexadecimal digits, such as FFD6B0.")
            inventory = LocalInventory(INVENTORY_PATH)
            uid = inventory.data.get("activeUserId")
            if not uid:
                raise ValueError("No signed-in account is ready. Start the preview, let Roblox sign in, then reopen this menu.")

            baseline = inventory.data.get("avatarBaselines", {}).get(str(uid), {})
            existing = inventory.data.get("localAvatars", {}).get(str(uid), baseline.get("avatarModel", {}))
            model = dict(existing) if isinstance(existing, dict) else {}
            if self.replace_assets.get() and rows:
                selected = rows
            elif rows:
                selected = list(model.get("assets", [])) + rows
                by_id = {}
                for item in selected:
                    asset_id = item.get("id", item.get("assetId")) if isinstance(item, dict) else item
                    if str(asset_id).isdigit():
                        by_id[int(asset_id)] = item
                selected = list(by_id.values())
            if rows:
                model["assets"] = selected
            if color:
                model["bodyColors"] = {key: color.lower() for key in (
                    "headColor", "torsoColor", "rightArmColor", "leftArmColor", "rightLegColor", "leftLegColor"
                )}
            inventory.apply_avatar("/v2/avatar/avatar", {"avatarModel": model}, baseline)
            self._refresh_account_status()
            messagebox.showinfo("Saved", f"Saved {len(rows)} asset ID(s) and body color to this account's avatar preview.")
        except (ValueError, TypeError, KeyError, OSError) as error:
            messagebox.showerror("Could not save avatar preview", str(error))

    def start_test(self):
        try:
            balance = int(self.balance.get().strip())
            if balance < 0:
                raise ValueError("Balance must be zero or greater.")
            self._parse_assets()
        except ValueError as error:
            messagebox.showerror("Check the test values", str(error))
            return

        settings_path = _data_root() / "local-cosmetic-previews.json"
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            settings = {}
        # Keep the WebView key logging active for the local balance display,
        # but let Roblox serve its original Robux page HTML and Send flow.
        settings["robuxBalancePreview"] = True
        settings["robuxPageHtmlReplacement"] = False
        settings["robuxBalance"] = balance
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps(settings, indent=2), encoding="utf-8")

        try:
            subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(START_SCRIPT),
                    "-Balance",
                    str(balance),
                    "-SimulateInventory",
                ],
                cwd=ROOT,
            )
            messagebox.showinfo(
                "Starting preview",
                "Windows may ask for Administrator approval for the redirect relay. "
                "Roblox will stay in the normal user session so its WebView can log keys.",
            )
        except OSError as error:
            messagebox.showerror("Could not start", str(error))

    def stop_test(self):
        try:
            subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-WindowStyle",
                    "Hidden",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(STOP_SCRIPT),
                ],
                cwd=ROOT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            messagebox.showinfo(
                "Stopping preview",
                "Approve the Windows Administrator prompt to stop the relay. "
                "Then close and reopen Roblox normally to return to its original pages.",
            )
        except OSError as error:
            messagebox.showerror("Could not stop preview", str(error))


if __name__ == "__main__":
    try:
        TestMenu().mainloop()
    except KeyboardInterrupt:
        # Ctrl+C in the launching console is a normal way to close this UI.
        pass
