import os
import tempfile
import unittest
from pathlib import Path

from roblox_webview_processes import resolve_player_path


class RobloxPlayerPathTests(unittest.TestCase):
    def test_explicit_executable_and_install_directory_override(self):
        with tempfile.TemporaryDirectory() as directory:
            install = Path(directory) / 'custom install'
            install.mkdir()
            executable = install / 'RobloxPlayerBeta.exe'
            executable.write_bytes(b'fixture')
            self.assertEqual(resolve_player_path(override=str(executable)), executable.resolve())
            self.assertEqual(resolve_player_path(override=str(install)), executable.resolve())

    def test_most_recent_installed_version_is_selected_across_managers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / 'Roblox' / 'Versions' / 'version-old' / 'RobloxPlayerBeta.exe'
            new = root / 'Fishstrap' / 'Versions' / 'version-new' / 'RobloxPlayerBeta.exe'
            old.parent.mkdir(parents=True)
            new.parent.mkdir(parents=True)
            old.write_bytes(b'old')
            new.write_bytes(b'new')
            os.utime(old, (100, 100))
            os.utime(new, (200, 200))
            self.assertEqual(resolve_player_path(local_appdata=directory), new.resolve())

    def test_missing_install_and_invalid_override_do_not_select_a_process(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(resolve_player_path(local_appdata=directory))
            self.assertIsNone(resolve_player_path(local_appdata=directory,
                override=str(Path(directory) / 'missing.exe')))


if __name__ == '__main__':
    unittest.main()
