import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch
from pathlib import Path

from xmodz_desktop import XmodzDesktop
from xmodz_services import XmodzLocalService


class XmodzDesktopSmokeTests(unittest.TestCase):
    def test_custom_display_controls_apply_invalid_input_and_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            service = XmodzLocalService(Path(directory) / 'inventory.json')
            try:
                app = XmodzDesktop(service=service)
            except tk.TclError as error:
                self.skipTest(f'Tk display is unavailable: {error}')
            app.withdraw()
            try:
                app.show_page('Custom Robux Display')
                with patch('xmodz_desktop.messagebox.showinfo'), patch('xmodz_desktop.messagebox.showerror') as errors:
                    app.robux_display_enabled.set(True)
                    app.robux_display_amount.set('100000')
                    app._apply_robux_display()
                    self.assertTrue(service.custom_robux_display()['enabled'])
                    self.assertEqual(service.custom_robux_display()['amount'], 100000)
                    app.robux_display_amount.set('-1')
                    app._apply_robux_display()
                    errors.assert_called_once()
                    self.assertEqual(service.custom_robux_display()['amount'], 100000)
                    app._reset_robux_display()
                    self.assertFalse(service.custom_robux_display()['enabled'])
                    app.update_idletasks()
            finally:
                app.destroy()

    def test_all_pages_build_without_starting_external_processes(self):
        with tempfile.TemporaryDirectory() as directory:
            service = XmodzLocalService(Path(directory) / 'inventory.json')
            try:
                app = XmodzDesktop(service=service)
            except tk.TclError as error:
                self.skipTest(f'Tk display is unavailable: {error}')
            app.withdraw()
            try:
                for page in app.PAGES:
                    with self.subTest(page=page):
                        app.show_page(page)
                        app.update_idletasks()
            finally:
                app.destroy()


if __name__ == '__main__':
    unittest.main()
