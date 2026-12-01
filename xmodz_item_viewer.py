"""Local item page and real purchase dialog for XMODZ-owned UI only."""
import queue
import threading
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

import body_assets
from local_inventory import ASSET_NAMES
from local_item_media import thumbnail

BG = '#f7f8fa'
INK = '#202735'
BLUE = '#326ce5'


class LocalItemViewer(tk.Toplevel):
    def __init__(self, parent, service, key, on_change=None):
        super().__init__(parent)
        self.service, self.key, self.on_change = service, str(key), on_change
        self.title('XMODZ — Local item viewer')
        self.configure(bg=BG)
        self.geometry('960x730')
        self.minsize(850, 650)
        self.results = queue.Queue()
        self.callbacks = {}
        self.next_job = 0
        self.busy = False
        self.confirmation = None
        self.closed = False
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        self.service.refresh()
        self.row = next((r for r in service.catalog_items() if r['metadataKey'] == self.key), None)
        if self.row is None:
            self.destroy()
            raise ValueError('The selected item is no longer in the local catalog.')
        self._build()
        self.poll = self.after(30, self._poll)

    def destroy(self):
        self.closed = True
        self.callbacks.clear()
        if hasattr(self, 'poll'):
            self.after_cancel(self.poll)
        super().destroy()

    def _label(self, parent, text='', **kwargs):
        label = tk.Label(parent, text=text, bg=BG, fg=INK, font=('Segoe UI', 10), **kwargs)
        label.pack(anchor='w', pady=4)
        return label

    def _work(self, operation, callback):
        self.next_job += 1
        job = self.next_job
        self.callbacks[job] = callback
        outbox = self.results
        def run():
            try:
                result = operation()
                outbox.put((job, result, None))
            except Exception as error:
                outbox.put((job, None, error))
        threading.Thread(target=run, daemon=True).start()

    def _poll(self):
        while True:
            try:
                job, result, error = self.results.get_nowait()
            except queue.Empty:
                break
            callback = self.callbacks.pop(job, None)
            if not self.closed and callback is not None:
                callback(result, error)
        if not self.closed:
            self.poll = self.after(30, self._poll)

    def _thumbnail(self, label, item, size):
        label.configure(text='Loading thumbnail…')
        def done(path, error):
            if not label.winfo_exists():
                return
            if error:
                label.configure(text='Thumbnail unavailable')
                return
            with Image.open(path) as source:
                image = source.convert('RGBA')
                image.thumbnail((size, size), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(image, master=self)
            label.configure(image=photo, text='', width=0, height=0)
            label.image = photo
        root, identifier, kind = self.service.inventory_path.parent, item['id'], item.get('itemType', 'Asset')
        self._work(lambda: thumbnail(root, identifier, kind), done)

    def _build(self):
        banner = tk.Label(self, text='XMODZ LOCAL PURCHASE  •  No real Robux or Roblox ownership changes',
                          bg='#e5edff', fg='#234eae', font=('Segoe UI', 10, 'bold'), pady=12)
        banner.pack(fill='x')
        content = tk.Frame(self, bg=BG, padx=24, pady=18)
        content.pack(fill='both', expand=True)
        top = tk.Frame(content, bg=BG)
        top.pack(fill='x')
        image_box = tk.Frame(top, bg='#e9ecf2', width=300, height=260)
        image_box.pack(side='left', padx=(0, 24))
        image_box.pack_propagate(False)
        self.item_image = tk.Label(image_box, bg='#e9ecf2', fg=INK)
        self.item_image.pack(fill='both', expand=True)
        self._thumbnail(self.item_image, self.row, 250)
        details = tk.Frame(top, bg=BG)
        details.pack(side='left', fill='both', expand=True)
        self._label(details, self.row['name'], wraplength=490, justify='left')
        self._label(details, f"{self.row['assetTypeName']}  •  {self.row['itemType']} ID {self.row['id']}")
        self.balance_label = self._label(details)
        price = self.row['price']
        self.buy_button = tk.Button(details, text='Price unavailable' if price is None else f'◈  {price:,}',
            command=self.open_confirmation, bg=BLUE, fg='white', activebackground='#2556be', activeforeground='white',
            relief='flat', font=('Segoe UI', 15, 'bold'), width=22, pady=10, cursor='hand2')
        self.buy_button.pack(anchor='w', pady=(12, 3))
        self._label(details, 'Buy for your local XMODZ inventory')
        self.notice = self._label(details, '', wraplength=470, justify='left')
        actions = tk.Frame(content, bg=BG)
        actions.pack(fill='x', pady=12)
        self.equip_button = tk.Button(actions, text='Equip locally', command=self.equip,
                                      bg=BLUE, fg='white', relief='flat', padx=18, pady=8)
        self.equip_button.pack(side='left')
        tk.Button(actions, text='Refresh item / balance', command=self.refresh, padx=12, pady=8).pack(side='left', padx=10)
        if hasattr(self.master, 'show_page'):
            tk.Button(actions, text='Open Avatar Studio', command=self._open_avatar_studio,
                      padx=12, pady=8).pack(side='left')
        self._label(content, 'Equipped outfit • 2D item thumbnails (not a 3D clothing render)')
        self.board = tk.Frame(content, bg=BG)
        self.board.pack(fill='both', expand=True)
        self._label(content, 'Avatar Studio can export the equipped model for a supported Roblox Studio NPC preview.', wraplength=850)
        self.refresh()

    def refresh(self):
        self.service.refresh()
        current = next((r for r in self.service.catalog_items() if r['metadataKey'] == self.key), None)
        if current:
            self.row = current
        owned = any(r['id'] == self.row['id'] and r['itemType'] == self.row['itemType']
                    for r in self.service.purchase_history())
        self.balance_label.configure(text=f'Local spending balance: ◈ {self.service.preview_balance():,}')
        price = self.row['price']
        self.buy_button.configure(text='Owned locally' if owned else 'Price unavailable' if price is None else f'◈  {price:,}',
                                  state='disabled' if owned or price is None or self.busy else 'normal')
        self.equip_button.configure(state='normal' if owned and not self.busy else 'disabled')
        for child in self.board.winfo_children():
            child.destroy()
        self.preview_asset_ids = []
        assets = self.service.avatar().get('assets', [])
        for index, asset in enumerate(assets[-12:]):
            self.preview_asset_ids.append(asset['id'])
            kind = body_assets.asset_type(asset)
            card = tk.Frame(self.board, bg='#e9ecf2', padx=5, pady=4)
            card.grid(row=index // 6, column=index % 6, padx=3, pady=3, sticky='nsew')
            image = tk.Label(card, bg='#e9ecf2', width=13, height=4)
            image.pack()
            tk.Label(card, text=ASSET_NAMES.get(kind, 'Asset'), bg='#e9ecf2', fg=INK, font=('Segoe UI', 8)).pack()
            tk.Label(card, text=str(asset['id']), bg='#e9ecf2', fg=INK, font=('Segoe UI', 8)).pack()
            self._thumbnail(image, dict(asset, itemType='Asset'), 76)
        if not assets:
            self._label(self.board, 'No items equipped locally yet.')
        elif len(assets) > 12:
            self._label(self.board, f'{len(assets) - 12} additional equipped items listed in Avatar Studio.')

    def _error(self, error):
        code = getattr(error, 'code', 'TransactionFailed')
        self.notice.configure(text=f'{code}: {error}', fg='#b32d39')

    def open_confirmation(self):
        if self.busy:
            return
        if self.confirmation is not None and self.confirmation.winfo_exists():
            self.confirmation.lift()
            return
        try:
            self.quote = self.service.prepare_purchase(self.key)
        except (ValueError, OSError) as error:
            self._error(error)
            return
        dialog = self.confirmation = tk.Toplevel(self)
        dialog.title('Confirm local purchase — XMODZ')
        dialog.configure(bg=BG, padx=26, pady=18)
        dialog.geometry('490x600')
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()
        dialog.protocol('WM_DELETE_WINDOW', self.cancel_confirmation)
        self._label(dialog, 'XMODZ LOCAL PURCHASE')
        image = tk.Label(dialog, bg=BG, height=8)
        image.pack()
        self._thumbnail(image, self.quote.item, 140)
        self._label(dialog, self.quote.item['name'], wraplength=425, justify='left')
        self._label(dialog, f"Would you like to purchase this item for {self.quote.item['price']:,} local Robux?", wraplength=425, justify='left')
        remaining = self.quote.balance - self.quote.item['price']
        self._label(dialog, f'Balance before: {self.quote.balance:,}  •  After: {remaining:,}' if remaining >= 0
                    else f'Balance before: {self.quote.balance:,} • Insufficient local balance', wraplength=425)
        self._label(dialog, 'Local simulation only. No Roblox transaction is sent.', wraplength=425)
        self.progress = ttk.Progressbar(dialog, mode='indeterminate')
        self.dialog_status = self._label(dialog, '', wraplength=425, justify='left')
        buttons = tk.Frame(dialog, bg=BG)
        buttons.pack(fill='x', pady=12)
        self.confirm_button = tk.Button(buttons, text='Buy Now', command=self.confirm_purchase,
                                       bg=BLUE, fg='white', relief='flat', padx=24, pady=10)
        self.confirm_button.pack(side='right')
        self.cancel_button = tk.Button(buttons, text='Cancel', command=self.cancel_confirmation, padx=22, pady=10)
        self.cancel_button.pack(side='right', padx=10)

    def cancel_confirmation(self):
        if self.busy:
            return
        if self.confirmation is not None and self.confirmation.winfo_exists():
            self.confirmation.destroy()
        self.confirmation = None

    def confirm_purchase(self):
        if self.busy:
            return
        self.busy = True
        self.confirm_button.configure(state='disabled', text='Purchasing…')
        self.cancel_button.configure(state='disabled')
        self.dialog_status.configure(text='Saving the local transaction…')
        self.progress.pack(fill='x')
        self.progress.start(12)
        service, quote = self.service, self.quote
        self._work(lambda: service.confirm_purchase(quote), self._purchase_finished)

    def _purchase_finished(self, receipt, error):
        self.busy = False
        self.progress.stop()
        self.progress.pack_forget()
        self.cancel_button.configure(state='normal', text='Done')
        if error:
            self._error(error)
            self.dialog_status.configure(text=f'{getattr(error, "code", "TransactionFailed")}: {error}', fg='#b32d39')
            self.confirm_button.configure(text='Reopen to retry', state='disabled')
        else:
            self.last_receipt = receipt
            self.notice.configure(text=f"Purchased locally! {receipt['price']:,} deducted. Balance: {receipt['balance']:,}.", fg='#187b43')
            self.dialog_status.configure(text=f"Purchase successful • Local balance {receipt['balance']:,}\nAvailable in Inventory and for local equipping.", fg='#187b43')
            self.confirm_button.configure(text='Equip Now', command=self._equip_from_confirmation, state='normal')
        self.refresh()
        if self.on_change:
            self.on_change()

    def _equip_from_confirmation(self):
        self.cancel_confirmation()
        self.equip()

    def _open_avatar_studio(self):
        self.master.show_page('Avatar Studio')
        self.destroy()

    def equip(self):
        try:
            self.service.equip_purchased_item(self.key)
        except (ValueError, OSError) as error:
            self._error(error)
            return
        self.refresh()
        self.notice.configure(text='Equipped locally. The outfit preview and saved avatar model are updated.', fg='#187b43')
        if self.on_change:
            self.on_change()
