"""XMODZ local-first Windows desktop application (Tkinter)."""
from __future__ import annotations

import json
import argparse
import re
import subprocess
import sys
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from local_inventory import ASSET_NAMES, number
from xmodz_services import XmodzLocalService
from xmodz_paths import diagnostics_root, project_root


ROOT = project_root()
BG = '#0d1118'
PANEL = '#151c26'
PANEL_2 = '#1c2633'
LINE = '#2a3544'
TEXT = '#e6edf5'
MUTED = '#91a0b1'
ACCENT = '#4f83ff'
GREEN = '#41c990'
RED = '#ff6f76'


class XmodzDesktop(tk.Tk):
    PAGES = ('Dashboard', 'Avatar Studio', 'Marketplace', 'Inventory',
             'Outfits', 'Animations', 'Custom Robux Display', 'Settings', 'Logs & Diagnostics')

    def __init__(self, service=None):
        super().__init__()
        self.title('XMODZ')
        self.geometry('1240x800')
        self.minsize(1020, 680)
        self.configure(bg=BG)
        self.service = service or XmodzLocalService()
        self.page = 'Dashboard'
        self._catalog_lookup = {}
        self._inventory_lookup = {}
        self._outfit_lookup = {}
        self._animation_lookup = {}
        self._item_viewers = {}
        self._configure_style()
        self._build_shell()
        self.show_page('Dashboard')

    def _configure_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use('clam')
        except tk.TclError:
            pass
        style.configure('TFrame', background=BG)
        style.configure('Panel.TFrame', background=PANEL)
        style.configure('TLabel', background=BG, foreground=TEXT, font=('Segoe UI', 10))
        style.configure('Panel.TLabel', background=PANEL, foreground=TEXT, font=('Segoe UI', 10))
        style.configure('Muted.TLabel', background=BG, foreground=MUTED, font=('Segoe UI', 9))
        style.configure('PanelMuted.TLabel', background=PANEL, foreground=MUTED, font=('Segoe UI', 9))
        style.configure('Title.TLabel', background=BG, foreground=TEXT, font=('Segoe UI', 22, 'bold'))
        style.configure('CardTitle.TLabel', background=PANEL, foreground=MUTED, font=('Segoe UI', 9))
        style.configure('CardValue.TLabel', background=PANEL, foreground=TEXT, font=('Segoe UI', 20, 'bold'))
        style.configure('TButton', font=('Segoe UI', 9, 'bold'), padding=(12, 8))
        style.configure('Accent.TButton', background=ACCENT, foreground='white')
        style.map('Accent.TButton', background=[('active', '#6c98ff')])
        style.configure('Treeview', background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, rowheight=31, borderwidth=0, font=('Segoe UI', 9))
        style.configure('Treeview.Heading', background=PANEL_2, foreground=TEXT,
                        relief='flat', font=('Segoe UI', 9, 'bold'))
        style.map('Treeview', background=[('selected', '#2b4d84')], foreground=[('selected', 'white')])
        style.configure('TEntry', fieldbackground=PANEL_2, foreground=TEXT, insertcolor=TEXT)
        style.configure('TCombobox', fieldbackground=PANEL_2, foreground=TEXT)

    def _build_shell(self):
        self.sidebar = tk.Frame(self, bg='#101720', width=220)
        self.sidebar.pack(side='left', fill='y')
        self.sidebar.pack_propagate(False)
        tk.Label(self.sidebar, text='XMODZ', bg='#101720', fg='white',
                 font=('Segoe UI', 20, 'bold')).pack(anchor='w', padx=22, pady=(24, 0))
        tk.Label(self.sidebar, text='LOCAL AVATAR WORKSPACE', bg='#101720', fg=MUTED,
                 font=('Segoe UI', 8, 'bold')).pack(anchor='w', padx=23, pady=(1, 20))
        self.nav_buttons = {}
        for label in self.PAGES:
            button = tk.Button(self.sidebar, text=label, anchor='w', command=lambda page=label: self.show_page(page),
                bg='#101720', fg=MUTED, activebackground=PANEL_2, activeforeground='white',
                relief='flat', bd=0, padx=18, pady=10, font=('Segoe UI', 10, 'bold'), cursor='hand2')
            button.pack(fill='x', padx=10, pady=2)
            self.nav_buttons[label] = button
        tk.Frame(self.sidebar, bg=LINE, height=1).pack(fill='x', padx=18, pady=(18, 10))
        tk.Label(self.sidebar, text='SIMULATION ONLY', bg='#101720', fg='#e7ba62',
                 font=('Segoe UI', 8, 'bold')).pack(anchor='w', padx=22)
        tk.Label(self.sidebar, text='Local purchases and avatar edits\ndo not change Roblox account data.',
                 bg='#101720', fg=MUTED, justify='left', font=('Segoe UI', 8),
                 wraplength=175).pack(anchor='w', padx=22, pady=(4, 0))

        main = tk.Frame(self, bg=BG)
        main.pack(side='left', fill='both', expand=True)
        self.header = tk.Frame(main, bg=BG, height=68)
        self.header.pack(fill='x', padx=28, pady=(18, 8))
        self.header.pack_propagate(False)
        self.header_status = tk.StringVar(value='Local profile not connected')
        tk.Label(self.header, textvariable=self.header_status, bg=BG, fg=MUTED,
                 font=('Segoe UI', 9)).pack(side='right', pady=12)
        self.page_area = tk.Frame(main, bg=BG)
        self.page_area.pack(fill='both', expand=True, padx=28, pady=(0, 24))
        self.refresh_header()

    def refresh_header(self):
        try:
            self.service.refresh()
            uid = self.service.user_id
            self.header_status.set(f'LAST OBSERVED PROFILE | {uid}' if uid else 'WAITING FOR ROBLOX SIGN-IN')
        except OSError:
            self.header_status.set('LOCAL PROFILE DATA UNAVAILABLE')

    def show_page(self, page):
        self.service.refresh()
        self.page = page
        for name, button in self.nav_buttons.items():
            button.configure(bg='#20304a' if name == page else '#101720',
                             fg='white' if name == page else MUTED)
        for child in self.page_area.winfo_children():
            child.destroy()
        self.refresh_header()
        builders = {
            'Dashboard': self._dashboard,
            'Avatar Studio': self._avatar_studio,
            'Marketplace': self._marketplace,
            'Inventory': self._inventory,
            'Outfits': self._outfits,
            'Animations': self._animations,
            'Settings': self._settings,
            'Custom Robux Display': self._custom_robux_display_page,
            'Logs & Diagnostics': self._logs,
        }
        builders[page]()

    def _heading(self, title, subtitle):
        ttk.Label(self.page_area, text=title, style='Title.TLabel').pack(anchor='w')
        ttk.Label(self.page_area, text=subtitle, style='Muted.TLabel').pack(anchor='w', pady=(3, 17))

    def _panel(self, parent, padding=16):
        frame = ttk.Frame(parent, style='Panel.TFrame', padding=padding)
        return frame

    def _card(self, parent, label, value):
        card = self._panel(parent, 16)
        ttk.Label(card, text=label.upper(), style='CardTitle.TLabel').pack(anchor='w')
        ttk.Label(card, text=value, style='CardValue.TLabel').pack(anchor='w', pady=(8, 0))
        return card

    def _tree(self, parent, columns, widths=None, height=10):
        tree = ttk.Treeview(parent, columns=columns, show='headings', height=height, selectmode='browse')
        widths = widths or {}
        for column in columns:
            tree.heading(column, text=column)
            tree.column(column, width=widths.get(column, 120), anchor='w', stretch=True)
        scroll = ttk.Scrollbar(parent, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        return tree

    def _dashboard(self):
        self._heading('Dashboard', 'Your local avatar workspace and simulation status.')
        uid = self.service.user_id
        assets = self.service.avatar().get('assets', [])
        relay = self.service.relay_status()
        cards = ttk.Frame(self.page_area)
        cards.pack(fill='x', pady=(0, 16))
        for label, value in (
            ('Profile', f'Observed | {uid}' if uid else 'Waiting for sign-in'),
            ('Preview balance', f'{self.service.preview_balance():,} local R$'),
            ('Equipped assets', str(len(assets))),
            ('Saved outfits', str(len(self.service.outfits()))),
        ):
            card = self._card(cards, label, value)
            card.pack(side='left', fill='both', expand=True, padx=(0, 10))

        relay_panel = self._panel(self.page_area, 12)
        relay_panel.pack(fill='x', pady=(0, 12))
        relay_text = f"Proxy relay: {relay['label']}" + (f" (PID {relay['pid']})" if relay['pid'] else '')
        relay_color = GREEN if relay['state'] == 'running' else MUTED
        ttk.Label(relay_panel, text=relay_text, style='Panel.TLabel', foreground=relay_color,
                  font=('Segoe UI', 10, 'bold')).pack(anchor='w')

        body = ttk.Frame(self.page_area)
        body.pack(fill='both', expand=True)
        left = self._panel(body, 18)
        left.pack(side='left', fill='both', expand=True, padx=(0, 12))
        right = self._panel(body, 18)
        right.pack(side='left', fill='both', expand=True)
        ttk.Label(left, text='Quick actions', style='Panel.TLabel', font=('Segoe UI', 13, 'bold')).pack(anchor='w')
        ttk.Label(left, text='Manage local appearance data. Roblox server state stays separate.',
                  style='PanelMuted.TLabel', wraplength=410).pack(anchor='w', pady=(4, 16))
        for label, page in (('Open Avatar Studio', 'Avatar Studio'), ('Browse local catalog', 'Marketplace'),
                            ('Manage saved outfits', 'Outfits'), ('Open Settings', 'Settings')):
            ttk.Button(left, text=label, command=lambda target=page: self.show_page(target)).pack(fill='x', pady=4)
        ttk.Label(right, text='Recent local purchases', style='Panel.TLabel',
                  font=('Segoe UI', 13, 'bold')).pack(anchor='w')
        purchases = self.service.purchase_history()[:6]
        if not purchases:
            ttk.Label(right, text='No simulated purchases in this local profile.', style='PanelMuted.TLabel').pack(anchor='w', pady=(14, 0))
        else:
            for row in purchases:
                line = ttk.Frame(right, style='Panel.TFrame')
                line.pack(fill='x', pady=5)
                ttk.Label(line, text=row['name'], style='Panel.TLabel').pack(side='left')
                ttk.Label(line, text=f"-{row['price']:,} local R$", style='PanelMuted.TLabel').pack(side='right')
        ttk.Label(right, text='All entries shown here are local simulations.', style='PanelMuted.TLabel').pack(anchor='w', pady=(14, 0))

    def _avatar_studio(self):
        self._heading('Avatar Studio', 'Edit the local avatar model. Changes are not saved to Roblox.')
        model = self.service.avatar()
        upper = ttk.Frame(self.page_area)
        upper.pack(fill='x', pady=(0, 12))
        ttk.Label(upper, text=f"Rig: {model.get('playerAvatarType', 'R15')}", style='Muted.TLabel').pack(side='left')
        ttk.Label(upper, text=f"{len(model.get('assets', []))} selected assets", style='Muted.TLabel').pack(side='right')
        content = ttk.Frame(self.page_area)
        content.pack(fill='both', expand=True)
        list_panel = self._panel(content, 12)
        list_panel.pack(side='left', fill='both', expand=True, padx=(0, 12))
        columns = ('Name', 'Type', 'Asset ID')
        self.avatar_tree = self._tree(list_panel, columns, {'Name': 300, 'Type': 170, 'Asset ID': 150}, height=14)
        self._avatar_rows = {}
        names_by_id = {number: name for number, name in ASSET_NAMES.items()}
        for item in model.get('assets', []):
            if not isinstance(item, dict):
                continue
            asset_id = item.get('id', item.get('assetId'))
            kind = item.get('assetType', {})
            kind_id = number(kind.get('id')) if isinstance(kind, dict) else number(kind)
            metadata = next((row for row in self.service.inventory.data.get('metadata', {}).values()
                             if isinstance(row, dict) and number(row.get('id')) == number(asset_id)), {})
            item_name = item.get('name') or metadata.get('name') or f'Asset {asset_id}'
            self.avatar_tree.insert('', 'end', iid=str(asset_id), values=(item_name, names_by_id.get(kind_id, 'Unknown'), asset_id))
            self._avatar_rows[str(asset_id)] = item
        controls = self._panel(content, 16)
        controls.pack(side='left', fill='y')
        ttk.Label(controls, text='Local preview controls', style='Panel.TLabel', font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        ttk.Label(controls, text='Add an item ID from your cached catalog.', style='PanelMuted.TLabel', wraplength=250).pack(anchor='w', pady=(5, 10))
        self.equip_id = tk.StringVar()
        ttk.Entry(controls, textvariable=self.equip_id, width=29).pack(fill='x', pady=(0, 7))
        ttk.Button(controls, text='Equip in local preview', command=self._equip_by_id).pack(fill='x', pady=3)
        ttk.Button(controls, text='Remove selected asset', command=self._remove_selected).pack(fill='x', pady=3)
        ttk.Separator(controls).pack(fill='x', pady=12)
        rig_row = ttk.Frame(controls, style='Panel.TFrame')
        rig_row.pack(fill='x', pady=4)
        self.rig_choice = tk.StringVar(value=model.get('playerAvatarType', 'R15'))
        ttk.Combobox(rig_row, textvariable=self.rig_choice, values=('R6', 'R15'), width=8, state='readonly').pack(side='left')
        ttk.Button(rig_row, text='Set rig', command=self._set_rig).pack(side='right')
        self.color_value = tk.StringVar(value='')
        ttk.Label(controls, text='Body color · hex RGB', style='PanelMuted.TLabel').pack(anchor='w', pady=(11, 3))
        ttk.Entry(controls, textvariable=self.color_value, width=29).pack(fill='x')
        ttk.Button(controls, text='Apply color locally', command=self._set_color).pack(fill='x', pady=(7, 0))
        ttk.Separator(controls).pack(fill='x', pady=12)
        ttk.Button(controls, text='Import avatar JSON', command=self._import_avatar).pack(fill='x', pady=3)
        ttk.Button(controls, text='Export avatar JSON', command=self._export_avatar).pack(fill='x', pady=3)
        ttk.Button(controls, text='Lobby to live game handoff', command=self._show_outfit_handoff).pack(fill='x', pady=3)
        ttk.Button(controls, text='Export Roblox Studio preview', command=self._export_studio_preview).pack(fill='x', pady=3)
        ttk.Label(controls, text='Preview rendering supports only selected captured heads and accessories. Body/clothing parity is not available here.',
                  style='PanelMuted.TLabel', wraplength=250).pack(anchor='w', pady=(18, 0))

    def _equip_by_id(self):
        item_id = self.equip_id.get().strip()
        row = next((r for r in self.service.catalog_items() if str(r['id']) == item_id), None)
        if not row:
            messagebox.showerror('Item not cached', 'Load this item in the local catalog first. Unknown ownership is never assumed.')
            return
        self._perform(lambda: self.service.equip_item(row['metadataKey']), 'Equipped in local preview.')

    def _remove_selected(self):
        selected = self.avatar_tree.selection()
        if not selected:
            messagebox.showinfo('Choose an asset', 'Select an equipped asset first.')
            return
        self._perform(lambda: self.service.remove_item(selected[0]), 'Removed from local preview.')

    def _set_rig(self):
        self._perform(lambda: self.service.set_rig(self.rig_choice.get()), 'Local rig selection saved.')

    def _set_color(self):
        self._perform(lambda: self.service.set_body_color(self.color_value.get()), 'Local body color saved.')

    def _import_avatar(self):
        path = filedialog.askopenfilename(parent=self, title='Import XMODZ avatar model',
            filetypes=(('XMODZ avatar JSON', '*.json'), ('All files', '*.*')))
        if path:
            self._perform(lambda: self.service.import_avatar(path), 'Avatar model imported to this local profile.')

    def _export_avatar(self):
        path = filedialog.asksaveasfilename(parent=self, title='Export XMODZ avatar model',
            defaultextension='.json', filetypes=(('XMODZ avatar JSON', '*.json'), ('All files', '*.*')))
        if path:
            self._perform(lambda: self.service.export_avatar(path), 'Avatar model exported. The file does not contain balance or account credentials.')

    def _show_outfit_handoff(self):
        import outfit_handoff
        try:
            report = self.service.outfit_handoff()
        except (ValueError, OSError, KeyError, TypeError) as error:
            messagebox.showerror('Handoff unavailable', str(error), parent=self)
            return None
        window = tk.Toplevel(self)
        window.title('Lobby to live game handoff')
        window.geometry('940x650')
        window.configure(bg=BG)
        window.transient(self)
        ttk.Label(window, text='Normal Roblox avatar handoff', style='Title.TLabel').pack(anchor='w', padx=20, pady=(16, 4))
        ttk.Label(window, text='Manual account-avatar workflow. Changes on Roblox are normally visible to other players.',
                  style='Muted.TLabel', wraplength=860).pack(anchor='w', padx=20)
        status = tk.StringVar(value='Snapshot of your existing selection; refresh to read the saved Roblox avatar.')
        ttk.Label(window, textvariable=status, style='Muted.TLabel', wraplength=860).pack(anchor='w', padx=20, pady=8)
        content = ttk.Frame(window)
        content.pack(fill='both', expand=True, padx=20)
        text = tk.Text(content, wrap='word', bg=PANEL, fg=TEXT, relief='flat', font=('Consolas', 10))
        scroll = ttk.Scrollbar(content, orient='vertical', command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        text.pack(fill='both', expand=True)
        current = {'report': report}
        pending = {'timer': None}

        def cancel_poll(event):
            if event.widget is window and pending['timer'] is not None:
                window.after_cancel(pending['timer'])
                pending['timer'] = None

        window.bind('<Destroy>', cancel_poll)

        def display(value):
            current['report'] = value
            text.configure(state='normal')
            text.delete('1.0', 'end')
            text.insert('1.0', outfit_handoff.checklist(value))
            text.configure(state='disabled')

        buttons = ttk.Frame(window)
        buttons.pack(fill='x', padx=20, pady=16)

        def refresh():
            refresh_button.configure(state='disabled')
            status.set('Reading the public saved-avatar API; your local outfit remains unchanged...')
            results = queue.Queue()

            def read():
                try:
                    results.put((self.service.outfit_handoff(refresh_platform=True), None))
                except (ValueError, OSError, KeyError, TypeError) as error:
                    results.put((None, str(error)))

            def poll():
                pending['timer'] = None
                if not window.winfo_exists():
                    return
                try:
                    value, error = results.get_nowait()
                except queue.Empty:
                    pending['timer'] = window.after(100, poll)
                    return
                refresh_button.configure(state='normal')
                if error:
                    status.set('Refresh failed: ' + error + ' Displayed snapshot has not been refreshed.')
                else:
                    display(value)
                    status.set('Saved platform appearance read at ' + value['checkedUtc'] + '. Live character rendering is unverified.')

            threading.Thread(target=read, daemon=True).start()
            pending['timer'] = window.after(100, poll)

        def export():
            path = filedialog.asksaveasfilename(parent=window, title='Export outfit handoff',
                defaultextension='.json', filetypes=(('JSON report', '*.json'), ('Text checklist', '*.txt')))
            if path:
                try:
                    self.service.export_outfit_handoff(path, current['report'])
                    status.set('Handoff exported. This file does not apply an outfit to Roblox.')
                except (ValueError, OSError) as error:
                    messagebox.showerror('Export failed', str(error), parent=window)

        refresh_button = ttk.Button(buttons, text='Refresh saved Roblox avatar', command=refresh)
        refresh_button.pack(side='left')
        ttk.Button(buttons, text='Open Roblox avatar editor',
                   command=lambda: webbrowser.open_new_tab(outfit_handoff.AVATAR_EDITOR_URL)).pack(side='left', padx=8)
        ttk.Button(buttons, text='Export checklist / JSON', command=export).pack(side='left')
        display(report)
        return window

    def _export_studio_preview(self):
        path = filedialog.asksaveasfilename(parent=self, title='Export Studio-only avatar preview',
            defaultextension='.rbxlx', filetypes=(('Roblox Studio place', '*.rbxlx'),))
        if path:
            self._perform(lambda: self.service.export_studio_preview(path),
                'Studio preview place exported. Open it in Roblox Studio and run its guarded NPC test. It does not edit your Roblox avatar or Player traffic.')

    def _marketplace(self):
        self._heading('Marketplace', 'Search cached catalog details or load public item details by ID. Purchases here are simulated locally.')
        toolbar = self._panel(self.page_area, 12)
        toolbar.pack(fill='x', pady=(0, 12))
        self.market_query = tk.StringVar()
        self.market_category = tk.StringVar(value='All')
        ttk.Entry(toolbar, textvariable=self.market_query, width=34).pack(side='left', padx=(0, 8))
        category_values = ('All', 'Assets', 'Bundles') + tuple(sorted(set(ASSET_NAMES.values())))
        ttk.Combobox(toolbar, textvariable=self.market_category, values=category_values,
                     state='readonly', width=20).pack(side='left', padx=(0, 8))
        ttk.Button(toolbar, text='Search cache', command=self._refresh_market).pack(side='left')
        link_row = ttk.Frame(self.page_area)
        link_row.pack(fill='x', pady=(0, 12))
        ttk.Label(link_row, text='Roblox item ID / link:', style='Muted.TLabel').pack(side='left', padx=(0, 7))
        self.market_id = tk.StringVar()
        ttk.Entry(link_row, textvariable=self.market_id).pack(side='left', fill='x', expand=True, padx=(0, 7))
        ttk.Button(link_row, text='Open item locally', command=self._fetch_catalog_item).pack(side='left')
        panel = self._panel(self.page_area, 10)
        panel.pack(fill='both', expand=True)
        self.market_tree = self._tree(panel, ('Name', 'Category', 'Price', 'ID'),
                                      {'Name': 360, 'Category': 180, 'Price': 120, 'ID': 190}, height=15)
        self._refresh_market()
        self.market_tree.bind('<Double-1>', lambda event: self._buy_selected())
        actions = ttk.Frame(self.page_area)
        actions.pack(fill='x', pady=(11, 0))
        ttk.Button(actions, text='Open item page / Buy locally', style='Accent.TButton', command=self._buy_selected).pack(side='left')
        ttk.Button(actions, text='Equip selected in preview', command=self._equip_market_selected).pack(side='left', padx=8)
        ttk.Button(actions, text='Link spending wallet to display', command=self._link_local_wallet).pack(side='left')
        ttk.Label(actions, text=f"Preview balance: {self.service.preview_balance():,} local R$", style='Muted.TLabel').pack(side='right')

    def _refresh_market(self):
        if not hasattr(self, 'market_tree'):
            return
        self.service.refresh()
        for node in self.market_tree.get_children():
            self.market_tree.delete(node)
        self._catalog_lookup = {}
        rows = self.service.catalog_items(self.market_query.get(), self.market_category.get())
        for row in rows:
            key = row['metadataKey']
            price = 'Unknown' if row['price'] is None else f"{row['price']:,} local R$"
            self.market_tree.insert('', 'end', iid=key, values=(row['name'], row['assetTypeName'], price, row['id']))
            self._catalog_lookup[key] = row

    def _selected_catalog_row(self):
        selected = self.market_tree.selection() if hasattr(self, 'market_tree') else ()
        return self._catalog_lookup.get(selected[0]) if selected else None

    def _fetch_catalog_item(self):
        item_id = self.market_id.get().strip()
        self.configure(cursor='watch')
        self.update_idletasks()
        try:
            row = self.service.fetch_catalog_item(item_id)
            self.show_page('Marketplace')
            self.market_tree.selection_set(row['metadataKey'])
            self.market_tree.see(row['metadataKey'])
            self._buy_selected()
        except (ValueError, OSError) as error:
            messagebox.showerror('Could not load Roblox item', str(error))
        finally:
            self.configure(cursor='')

    def _buy_selected(self):
        row = self._selected_catalog_row()
        if not row:
            messagebox.showinfo('Choose an item', 'Select an item from the catalog list.')
            return
        from xmodz_item_viewer import LocalItemViewer
        key = row['metadataKey']
        viewer = self._item_viewers.get(key)
        if viewer is not None and viewer.winfo_exists():
            viewer.lift()
            return
        try:
            self._item_viewers[key] = LocalItemViewer(self, self.service, key,
                on_change=lambda: self.show_page(self.page))
        except (ValueError, OSError) as error:
            messagebox.showerror('Could not open item', str(error))

    def _link_local_wallet(self):
        self._perform(self.service.link_local_spending_balance,
            'The local spending wallet now supplies the supported balance display. Local purchases deduct from this wallet; Roblox purchases still use real Robux.')

    def _equip_market_selected(self):
        row = self._selected_catalog_row()
        if not row:
            messagebox.showinfo('Choose an item', 'Select a cached item first.')
            return
        self._perform(lambda: self.service.equip_item(row['metadataKey']), 'Equipped in local preview.')

    def _inventory(self):
        self._heading('Inventory', 'Items recorded in this local profile. Simulated items are not Roblox-owned.')
        panel = self._panel(self.page_area, 10)
        panel.pack(fill='both', expand=True)
        self.inventory_tree = self._tree(panel, ('Item', 'Category', 'Price', 'Status'),
            {'Item': 360, 'Category': 180, 'Price': 150, 'Status': 220}, height=15)
        self._inventory_lookup = {}
        for index, row in enumerate(self.service.purchase_history()):
            iid = f'{row["collectibleItemId"]}-{index}'
            self.inventory_tree.insert('', 'end', iid=iid,
                values=(row['name'], row.get('assetTypeName', row.get('itemType', 'Asset')), f"{row['price']:,} local R$", 'Local simulation'))
            self._inventory_lookup[iid] = row
        controls = ttk.Frame(self.page_area)
        controls.pack(fill='x', pady=(10, 0))
        ttk.Button(controls, text='Equip selected in preview', command=self._equip_inventory_selected).pack(side='left')
        ttk.Button(controls, text='Remove selected from preview', command=self._remove_inventory_selected).pack(side='left', padx=8)
        ttk.Label(controls, text=f"{len(self._inventory_lookup)} local purchase records", style='Muted.TLabel').pack(side='right')

    def _selected_inventory_row(self):
        selected = self.inventory_tree.selection() if hasattr(self, 'inventory_tree') else ()
        return self._inventory_lookup.get(selected[0]) if selected else None

    def _equip_inventory_selected(self):
        row = self._selected_inventory_row()
        if not row:
            messagebox.showinfo('Choose an item', 'Select a locally recorded item first.')
            return
        self._perform(lambda: self.service.equip_item(row['collectibleItemId']), 'Equipped in local preview.')

    def _remove_inventory_selected(self):
        row = self._selected_inventory_row()
        if not row or not row.get('id'):
            messagebox.showinfo('Choose an item', 'Select a locally recorded asset first.')
            return
        self._perform(lambda: self.service.remove_item(row['id']), 'Removed from local preview.')

    def _outfits(self):
        self._heading('Outfits', 'Save and restore snapshots belonging to this local profile.')
        panel = self._panel(self.page_area, 10)
        panel.pack(fill='both', expand=True)
        self.outfit_tree = self._tree(panel, ('Name', 'Type', 'Saved', 'ID'),
            {'Name': 360, 'Type': 160, 'Saved': 260, 'ID': 180}, height=15)
        self._outfit_lookup = {}
        for row in self.service.outfits():
            iid = str(row['id'])
            self.outfit_tree.insert('', 'end', iid=iid,
                values=(row.get('name', 'Local outfit'), row.get('outfitType', 'Avatar'), row.get('created', ''), iid))
            self._outfit_lookup[iid] = row
        controls = ttk.Frame(self.page_area)
        controls.pack(fill='x', pady=(10, 0))
        ttk.Button(controls, text='Save current outfit', style='Accent.TButton', command=self._save_outfit).pack(side='left')
        ttk.Button(controls, text='Wear locally', command=self._wear_outfit).pack(side='left', padx=8)
        ttk.Button(controls, text='Rename', command=self._rename_outfit).pack(side='left')
        ttk.Button(controls, text='Delete', command=self._delete_outfit).pack(side='left', padx=8)

    def _selected_outfit(self):
        selected = self.outfit_tree.selection() if hasattr(self, 'outfit_tree') else ()
        return selected[0] if selected else None

    def _save_outfit(self):
        name = simpledialog.askstring('Save outfit', 'Name this local outfit:', parent=self)
        if name is None:
            return
        self._perform(lambda: self.service.save_outfit(name), 'Local outfit saved.')

    def _wear_outfit(self):
        outfit_id = self._selected_outfit()
        if not outfit_id:
            messagebox.showinfo('Choose an outfit', 'Select a saved outfit first.')
            return
        self._perform(lambda: self.service.wear_outfit(outfit_id), 'Local outfit loaded.')

    def _rename_outfit(self):
        outfit_id = self._selected_outfit()
        if not outfit_id:
            messagebox.showinfo('Choose an outfit', 'Select a saved outfit first.')
            return
        current = self._outfit_lookup[outfit_id].get('name', '')
        name = simpledialog.askstring('Rename outfit', 'New outfit name:', initialvalue=current, parent=self)
        if name is None:
            return
        self._perform(lambda: self.service.rename_outfit(outfit_id, name), 'Outfit renamed.')

    def _delete_outfit(self):
        outfit_id = self._selected_outfit()
        if not outfit_id:
            messagebox.showinfo('Choose an outfit', 'Select a saved outfit first.')
            return
        if messagebox.askyesno('Delete local outfit', 'Delete this saved local outfit?'):
            self._perform(lambda: self.service.delete_outfit(outfit_id), 'Local outfit deleted.')

    def _animations(self):
        self._heading('Animations', 'Manage cached animation assets and local emote slots. Playback preview is not implemented.')
        assets = self.service.local_animation_items()
        panel = self._panel(self.page_area, 10)
        panel.pack(fill='both', expand=True)
        self.animation_tree = self._tree(panel, ('Name', 'Category', 'Asset ID'),
            {'Name': 380, 'Category': 210, 'Asset ID': 200}, height=13)
        self._animation_lookup = {}
        for row in assets:
            iid = row['collectibleItemId']
            self.animation_tree.insert('', 'end', iid=iid,
                values=(row['name'], row['assetTypeName'], row['id']))
            self._animation_lookup[iid] = row
        slots = ', '.join(f"{row.get('position')}: {row.get('assetName')}" for row in self.service.emotes()) or 'No emotes assigned'
        ttk.Label(self.page_area, text=f'Local emote slots: {slots}', style='Muted.TLabel').pack(anchor='w', pady=(9, 4))
        controls = ttk.Frame(self.page_area)
        controls.pack(fill='x')
        ttk.Button(controls, text='Equip selected animation locally', command=self._equip_animation).pack(side='left')
        ttk.Button(controls, text='Assign selected emote to slot', command=self._assign_emote).pack(side='left', padx=8)

    def _selected_animation(self):
        selected = self.animation_tree.selection() if hasattr(self, 'animation_tree') else ()
        return self._animation_lookup.get(selected[0]) if selected else None

    def _equip_animation(self):
        row = self._selected_animation()
        if not row:
            messagebox.showinfo('Choose an animation', 'Select a cached animation first.')
            return
        self._perform(lambda: self.service.equip_purchased_item(row['collectibleItemId']), 'Animation asset added to local model.')

    def _assign_emote(self):
        row = self._selected_animation()
        if not row or row.get('assetTypeId') != 61:
            messagebox.showinfo('Choose an emote', 'Select a cached EmoteAnimation asset.')
            return
        slot = simpledialog.askinteger('Assign emote', 'Choose a slot from 1 to 8:', minvalue=1, maxvalue=8, parent=self)
        if slot is None:
            return
        self._perform(lambda: self.service.set_emote_slot(slot, row['id']), 'Local emote slot saved.')

    def _settings(self):
        self._heading('Settings', 'Local preview controls and helper processes.')
        panel = self._panel(self.page_area, 18)
        panel.pack(fill='x', pady=(0, 12))
        ttk.Label(panel, text='Simulated balance', style='Panel.TLabel', font=('Segoe UI', 13, 'bold')).pack(anchor='w')
        ttk.Label(panel, text='This value belongs only to the local simulation; it is not your Roblox balance.',
                  style='PanelMuted.TLabel').pack(anchor='w', pady=(4, 10))
        row = ttk.Frame(panel, style='Panel.TFrame')
        row.pack(fill='x')
        self.balance_value = tk.StringVar(value=str(self.service.preview_balance()))
        ttk.Entry(row, textvariable=self.balance_value, width=22).pack(side='left')
        ttk.Button(row, text='Save local balance', command=self._save_balance).pack(side='left', padx=8)
        ttk.Label(row, text=f"Current: {self.service.preview_balance():,} local R$", style='PanelMuted.TLabel').pack(side='left', padx=12)

        proxy = self._panel(self.page_area, 18)
        proxy.pack(fill='x', pady=(0, 12))
        ttk.Label(proxy, text='Local preview relay', style='Panel.TLabel', font=('Segoe UI', 13, 'bold')).pack(anchor='w')
        ttk.Label(proxy, text='The helper restarts the selected Roblox Player and enables local inventory/purchase simulation.',
                  style='PanelMuted.TLabel', wraplength=780).pack(anchor='w', pady=(4, 12))
        buttons = ttk.Frame(proxy, style='Panel.TFrame')
        buttons.pack(anchor='w')
        ttk.Button(buttons, text='Start local preview', style='Accent.TButton', command=self._start_preview).pack(side='left')
        ttk.Button(buttons, text='Stop local preview', command=self._stop_preview).pack(side='left', padx=8)

        player = self._panel(self.page_area, 18)
        player.pack(fill='x', pady=(0, 12))
        ttk.Label(player, text='Roblox Player installation', style='Panel.TLabel',
                  font=('Segoe UI', 13, 'bold')).pack(anchor='w')
        installation = self.service.player_installation()
        status = 'Found' if installation['valid'] else 'Not found'
        ttk.Label(player, text=f"{status} | {installation['source']}",
                  style='PanelMuted.TLabel').pack(anchor='w', pady=(4, 8))
        self.player_path_value = tk.StringVar(value=installation['path'])
        path_row = ttk.Frame(player, style='Panel.TFrame')
        path_row.pack(fill='x')
        ttk.Entry(path_row, textvariable=self.player_path_value).pack(side='left', fill='x', expand=True)
        ttk.Button(path_row, text='Browse', command=self._browse_player_path).pack(side='left', padx=(8, 0))
        ttk.Button(path_row, text='Save path', command=self._save_player_path).pack(side='left', padx=(8, 0))
        ttk.Button(path_row, text='Auto-detect', command=self._reset_player_path).pack(side='left', padx=(8, 0))

        note = self._panel(self.page_area, 18)
        note.pack(fill='x')
        ttk.Label(note, text='Privacy and local headshot preview', style='Panel.TLabel', font=('Segoe UI', 13, 'bold')).pack(anchor='w')
        ttk.Label(note, text='Account-associated local data is stored under diagnostics. Review captures and logs before sharing this folder.',
                  style='PanelMuted.TLabel', wraplength=780).pack(anchor='w', pady=(4, 0))
        self.headshot_preview_value = tk.BooleanVar(value=self.service.local_headshot_preview_enabled())
        ttk.Checkbutton(note, text='Match profile portrait to outfit (head, shoulders and chest)',
            variable=self.headshot_preview_value, command=self._toggle_headshot_preview).pack(anchor='w', pady=(10, 2))
        ttk.Label(note, text='Requires the local preview relay and an open Roblox session. The portrait changes in this client; your public account picture stays unchanged.',
                  style='PanelMuted.TLabel', wraplength=780).pack(anchor='w')

    def _save_balance(self):
        result = self._perform(lambda: self.service.set_preview_balance(self.balance_value.get()), 'Local preview balance saved.')
        if result is not None:
            self.show_page('Settings')

    def _custom_robux_display_page(self):
        self._heading('Custom Robux Display', 'Configure the supported Roblox client balance display.')
        config = self.service.custom_robux_display()
        panel = self._panel(self.page_area, 18)
        panel.pack(fill='x', pady=(0, 12))
        ttk.Label(panel, text='Custom Robux Display', style='Panel.TLabel',
                  font=('Segoe UI', 13, 'bold')).pack(anchor='w')
        ttk.Label(panel, text='Local visual simulation in supported Roblox balance responses. Does not grant real Robux.',
                  style='PanelMuted.TLabel').pack(anchor='w', pady=(4, 6))
        self.robux_display_enabled = tk.BooleanVar(value=config['enabled'])
        self.robux_display_amount = tk.StringVar(value=str(config['amount']))
        self.robux_display_wallet = tk.BooleanVar(value=config.get('source') == 'wallet')
        ttk.Checkbutton(panel, text='Enable Custom Robux Display', variable=self.robux_display_enabled,
                        command=self._toggle_robux_display).pack(anchor='w')
        ttk.Checkbutton(panel, text='Show local spending wallet (local purchases reduce this display)',
                        variable=self.robux_display_wallet).pack(anchor='w')
        row = ttk.Frame(panel, style='Panel.TFrame')
        row.pack(fill='x', pady=6)
        ttk.Label(row, text='Custom Robux amount', style='Panel.TLabel').pack(side='left', padx=(0, 8))
        ttk.Entry(row, textvariable=self.robux_display_amount, width=18).pack(side='left')
        ttk.Button(row, text='Apply', command=self._apply_robux_display).pack(side='left', padx=8)
        ttk.Button(row, text='Reset to original display', command=self._reset_robux_display).pack(side='left')
        ttk.Label(panel, text=f"{'ENABLED' if config['enabled'] else 'DISABLED'} | Configured display amount: {config['amount']}",
                  style='Panel.TLabel').pack(anchor='w')
        ttk.Label(panel, text='Status: ' + config['status'], style='PanelMuted.TLabel', wraplength=780).pack(anchor='w', pady=4)
        ttk.Button(panel, text='Refresh status', command=lambda: self.show_page('Custom Robux Display')).pack(anchor='w', pady=4)
        ttk.Label(panel, text='Apply affects the next balance read. Refresh the Roblox view, or restart the Player if its balance stays cached. Start the display relay below if needed.',
                  style='PanelMuted.TLabel', wraplength=780).pack(anchor='w')
        ttk.Button(panel, text='Start display relay', command=self._start_display_relay).pack(anchor='w', pady=(6, 0))
        ttk.Button(panel, text='Open local purchase marketplace', command=lambda: self.show_page('Marketplace')).pack(anchor='w', pady=6)

    def _toggle_robux_display(self):
        if self.robux_display_enabled.get():
            self._apply_robux_display()
        else:
            self._reset_robux_display()

    def _apply_robux_display(self):
        result = self._perform(lambda: self.service.set_custom_robux_display(
            self.robux_display_enabled.get(), self.robux_display_amount.get(),
            'wallet' if self.robux_display_wallet.get() else 'fixed'),
            'Custom Robux Display saved. Reopen the Roblox balance view to refresh it.')
        if result is not None:
            self.show_page('Custom Robux Display')
        else:
            self.robux_display_enabled.set(self.service.custom_robux_display()['enabled'])

    def _reset_robux_display(self):
        result = self._perform(self.service.reset_custom_robux_display,
            'Custom display disabled. The next supported Roblox read uses the original balance.')
        if result is not None:
            self.show_page('Custom Robux Display')

    def _start_display_relay(self):
        if not messagebox.askokcancel('Start balance display relay',
                'Restart the selected Roblox Player with the saved local balance display settings?'):
            return
        command = ['powershell.exe', '-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass',
                   '-File', str(ROOT / 'start_currency_edit.ps1')]
        try:
            subprocess.Popen(command, cwd=ROOT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError as error:
            messagebox.showerror('Could not start display relay', str(error))

    def _browse_player_path(self):
        selected = filedialog.askopenfilename(parent=self, title='Select RobloxPlayerBeta.exe',
            filetypes=(('Roblox Player', 'RobloxPlayerBeta.exe'), ('Executable files', '*.exe')))
        if selected:
            self.player_path_value.set(selected)

    def _save_player_path(self):
        self._perform(lambda: self.service.set_player_installation(self.player_path_value.get()),
                      'Roblox Player path saved for XMODZ launch helpers.')

    def _reset_player_path(self):
        self._perform(lambda: self.service.set_player_installation(''),
                      'Roblox Player path cleared; automatic discovery is enabled.')

    def _toggle_headshot_preview(self):
        enabled = self.headshot_preview_value.get()
        message = 'Local headshot preview enabled.' if enabled else 'Local headshot preview disabled.'
        result = self._perform(lambda: self.service.set_local_headshot_preview(enabled), message)
        if result is None and hasattr(self, 'headshot_preview_value'):
            self.headshot_preview_value.set(not enabled)

    def _start_preview(self):
        installation = self.service.player_installation()
        if not installation['valid']:
            messagebox.showerror('Roblox Player not found',
                'Select an installed RobloxPlayerBeta.exe in Settings before starting the local preview.')
            return
        if not messagebox.askokcancel('Start local preview',
                'This restarts the selected Roblox Player and enables local purchase/avatar simulation. Continue?'):
            return
        script = ROOT / 'start_local_preview.ps1'
        command = ['powershell.exe', '-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass',
                   '-File', str(script)]
        try:
            subprocess.Popen(command, cwd=ROOT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            messagebox.showinfo('Preview starting', 'Approve the requested Windows prompt if shown. The helper may restart Roblox.')
        except OSError as error:
            messagebox.showerror('Could not start preview', str(error))

    def _stop_preview(self):
        if not messagebox.askokcancel('Stop local preview', 'Stop the known XMODZ relay and watcher?'):
            return
        script = ROOT / 'stop_currency_edit.ps1'
        command = ['powershell.exe', '-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass',
                   '-File', str(script)]
        try:
            subprocess.Popen(command, cwd=ROOT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            messagebox.showinfo('Stop requested', 'The stop script has been launched. Check Logs & Diagnostics for its latest status.')
        except OSError as error:
            messagebox.showerror('Could not stop preview', str(error))

    def _logs(self):
        self._heading('Logs & Diagnostics', 'A filtered view of local status messages. Raw captures and TLS key files are not opened here.')
        status_file = diagnostics_root() / 'current-session-health.json'
        status = self._panel(self.page_area, 16)
        status.pack(fill='x', pady=(0, 12))
        try:
            report = json.loads(status_file.read_text(encoding='utf-8'))
            mode = str(report.get('mode', 'No mode recorded'))
            counts = report.get('counts', {})
            text = f"Last status snapshot: {mode}\nRequests: {counts.get('requests', 'n/a')} · Relay errors: {counts.get('relay_errors', 'n/a')}"
        except (OSError, ValueError):
            text = 'No local session health snapshot is available.'
        relay = self.service.relay_status()
        text = f"Live relay check: {relay['label']}" + (f" (PID {relay['pid']})" if relay['pid'] else '') + '\n' + text
        ttk.Label(status, text=text, style='PanelMuted.TLabel', wraplength=880, justify='left').pack(anchor='w')
        panel = self._panel(self.page_area, 12)
        panel.pack(fill='both', expand=True)
        self.log_box = tk.Text(panel, wrap='word', bg=PANEL, fg=TEXT, insertbackground=TEXT,
            relief='flat', font=('Consolas', 9), height=20)
        scroll = ttk.Scrollbar(panel, orient='vertical', command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=scroll.set)
        self.log_box.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.log_box.insert('1.0', self._safe_log_lines())
        self.log_box.configure(state='disabled')

    def _safe_log_lines(self):
        path = ROOT / 'session-relay.stdout.log'
        allowed = ('[READY]', '[RELAY ERROR]', '[LOCAL INVENTORY]', '[LOCAL AVATAR',
                   '[LOCAL OUTFIT]', '[LOCAL HEADSHOT', '[MOCK BLOCKED]', '[MOCK RESPONSE SENT]')
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            return 'No session relay log is available.'
        safe = [line for line in lines if line.startswith(allowed)]
        safe = safe[-100:]
        if not safe:
            return 'No filtered status lines were found. The log can be stale; check current process state before relying on it.'
        # Avoid exposing workstation paths in diagnostic text.
        return '\n'.join(re.sub(r'[A-Za-z]:\\Users\\[^\\]+', '<user-path>', line) for line in safe)

    def _perform(self, operation, success_message):
        try:
            result = operation()
            self.show_page(self.page)
            messagebox.showinfo('Saved locally', success_message)
            return result
        except (ValueError, OSError, KeyError, TypeError) as error:
            messagebox.showerror('XMODZ local operation failed', str(error))
            return None


def main():
    parser = argparse.ArgumentParser(description='XMODZ local desktop')
    parser.add_argument('--marketplace', action='store_true', help='open the local purchase marketplace')
    parser.add_argument('--item', help='open a public Roblox catalog/bundle item link in the local viewer')
    args = parser.parse_args()
    try:
        app = XmodzDesktop()
        if args.marketplace or args.item:
            app.show_page('Marketplace')
        if args.item:
            app.market_id.set(args.item)
            app.after(50, app._fetch_catalog_item)
        app.mainloop()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        try:
            messagebox.showerror('XMODZ could not start', f'{type(error).__name__}: {error}')
        except tk.TclError:
            print(f'XMODZ could not start: {type(error).__name__}: {error}', file=sys.stderr)
        raise


if __name__ == '__main__':
    main()
