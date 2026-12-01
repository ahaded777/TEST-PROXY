"""Explicit HTTPS proxy mode used on macOS instead of the process redirector."""
import argparse
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import roblox_launcher as launcher
from session_currency_proxy import proxy_mode, PLAYER_PROCESS


def arguments(**changes):
    fields = dict(observe_avatar=False, simulate_inventory=False, simulate_purchases=False,
                  local_game_skins=False, capture_game_udp=False, capture_avatar_assets=False,
                  capture_purchases=False, balance=1337, player=None, check=False,
                  dry_run=False, startup_timeout=1)
    return argparse.Namespace(**(fields | changes))


class ProxyModeTests(unittest.TestCase):
    def test_clothing_preview_uses_explicit_proxy_and_enables_inventory_and_assets(self):
        with patch.object(launcher.sys,'platform','darwin'):
            command=launcher.relay_command(arguments(local_clothing_preview=True))
            for flag in ('--proxy-port','--simulate-inventory','--capture-avatar-assets','--local-clothing-preview'):
                self.assertIn(flag,command)
            self.assertNotIn('--local-game-skins',command)
            self.assertNotIn('--capture-game-udp',command)

    def test_relay_mode_selection(self):
        self.assertEqual(proxy_mode(SimpleNamespace(proxy_port=8877)), 'regular@127.0.0.1:8877')
        self.assertEqual(proxy_mode(SimpleNamespace(proxy_port=None)), f'local:{PLAYER_PROCESS}')
        self.assertEqual(proxy_mode(SimpleNamespace()), f'local:{PLAYER_PROCESS}')

    def test_mac_relay_command_listens_as_proxy_except_for_udp_capture(self):
        with patch.object(launcher.sys, 'platform', 'darwin'):
            command = launcher.relay_command(arguments(simulate_inventory=True))
            self.assertEqual(command[command.index('--proxy-port') + 1], str(launcher.PROXY_PORT))
            self.assertNotIn('--proxy-port', launcher.relay_command(arguments(capture_game_udp=True)))
        with patch.object(launcher.sys, 'platform', 'win32'):
            self.assertNotIn('--proxy-port', launcher.relay_command(arguments(simulate_inventory=True)))

    def test_mac_launch_passes_proxy_environment_to_open(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / 'Roblox.app/Contents/MacOS/RobloxPlayer'
            keylog = str(root / 'diagnostics/roblox-tls.keys')
            player = Mock(pid=7)
            player.create_time.return_value = 100
            player.status.return_value = 'running'
            player.cmdline.return_value = ['RobloxPlayer']
            player.environ.return_value = {'SSLKEYLOGFILE': keylog}
            clock = [0]
            def now():
                clock[0] += .5
                return clock[0]
            with patch.object(launcher, 'ROOT', root), patch.object(launcher.sys, 'platform', 'darwin'), \
                 patch.object(launcher.time, 'time', return_value=100), \
                 patch.object(launcher.time, 'monotonic', side_effect=now), patch.object(launcher.time, 'sleep'), \
                 patch.object(launcher, 'matching_players', return_value=[player]), \
                 patch.object(launcher.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
                self.assertIs(launcher.launch_player(executable, proxy_port=8877), player)
                command = run.call_args.args[0]
                self.assertIn('SSLKEYLOGFILE=' + keylog, command)
                self.assertIn('https_proxy=http://127.0.0.1:8877', command)
                self.assertIn('HTTPS_PROXY=http://127.0.0.1:8877', command)
                launcher.launch_player(executable)
                self.assertFalse(any('proxy' in part for part in run.call_args.args[0]))


if __name__ == '__main__':
    unittest.main()
