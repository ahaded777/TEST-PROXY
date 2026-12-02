import json
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

import outfit_handoff
from xmodz_desktop import XmodzDesktop
from xmodz_services import XmodzLocalService


class HandoffDesktopTests(unittest.TestCase):
    def test_dialog_refresh_export_and_official_editor_link(self):
        with tempfile.TemporaryDirectory() as directory:
            inventory = Path(directory) / 'inventory.json'
            model = {'assets': [{'id': 101, 'assetType': {'id': 8}}], 'playerAvatarType': 'R15'}
            inventory.write_text(json.dumps({'activeUserId': 42,
                'localAvatars': {'42': model}, 'metadata': {}, 'purchases': []}), encoding='utf-8')
            service = XmodzLocalService(inventory, Path(directory) / 'settings.json')
            before = inventory.read_bytes()
            try:
                app = XmodzDesktop(service=service)
            except tk.TclError as error:
                self.skipTest(f'Tk is unavailable: {error}')
            app.withdraw()
            try:
                def buttons(widget):
                    found = {}
                    for child in widget.winfo_children():
                        if child.winfo_class() == 'TButton':
                            found[child.cget('text')] = child
                        found.update(buttons(child))
                    return found
                window = app._show_outfit_handoff()
                window.withdraw()
                controls = buttons(window)
                with patch('xmodz_desktop.webbrowser.open_new_tab') as open_tab:
                    controls['Open Roblox avatar editor'].invoke()
                open_tab.assert_called_once_with(outfit_handoff.AVATAR_EDITOR_URL)
                with patch('outfit_handoff.fetch_platform_avatar', return_value={
                        'userId': 42, 'avatarModel': model, 'checkedUtc': 'test'}):
                    button = controls['Refresh saved Roblox avatar']
                    button.invoke()
                    deadline = time.monotonic() + 3
                    while str(button.cget('state')) == 'disabled' and time.monotonic() < deadline:
                        app.update()
                        time.sleep(.01)
                    self.assertEqual(str(button.cget('state')), 'normal')
                destination = Path(directory) / 'handoff.json'
                with patch('xmodz_desktop.filedialog.asksaveasfilename', return_value=str(destination)):
                    controls['Export checklist / JSON'].invoke()
                exported = json.loads(destination.read_text(encoding='utf-8'))
                self.assertEqual(exported['referenceSource'], 'public_platform_avatar')
                self.assertEqual(exported['comparison']['assets'], 'matches')
                self.assertFalse(exported['liveAppearanceVerified'])
                self.assertEqual(inventory.read_bytes(), before)
            finally:
                app.destroy()


if __name__ == '__main__':
    unittest.main()
