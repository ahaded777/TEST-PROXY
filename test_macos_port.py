"""Portable regressions: no Player launches, live interception, or account writes."""
import argparse
import asyncio
import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import psutil
from aioquic.quic.crypto import CryptoPair
from aioquic.quic.packet import QuicPacketType, QuicFrameType
from aioquic.quic.packet_builder import QuicPacketBuilder
from aioquic.tls import CipherSuite

import auto_game_skins
import decode_game_quic
import game_skin_relay
import prepare_game_skin_test
import roblox_launcher as launcher
import roblox_runtime as runtime
from session_currency_proxy import Relay
from udp_capture import GameCapture


def arguments(**changes):
    fields = dict(observe_avatar=False, simulate_inventory=False, simulate_purchases=False,
                  local_game_skins=False, capture_game_udp=False, capture_avatar_assets=False,
                  balance=1337, player=None, check=False, dry_run=False, startup_timeout=1)
    return argparse.Namespace(**(fields | changes))


class LauncherTests(unittest.TestCase):
    def test_inventory_simulation_keeps_optional_model_capture_disabled(self):
        command=launcher.relay_command(arguments(simulate_inventory=True))
        self.assertNotIn('--capture-avatar-assets',command)
        self.assertNotIn('--local-game-skins',command)
        explicit=launcher.relay_command(arguments(simulate_inventory=True,capture_avatar_assets=True))
        self.assertIn('--capture-avatar-assets',explicit)

    def test_mac_launch_uses_scoped_environment_and_returns_real_player(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);executable=root/'Roblox Test.app/Contents/MacOS/RobloxPlayer'
            actual=Mock(pid=123);actual.create_time.return_value=100
            actual.status.return_value='running'
            actual.cmdline.return_value=['RobloxPlayer']
            actual.environ.return_value={'SSLKEYLOGFILE':str(root/'diagnostics/roblox-tls.keys')}
            tray=Mock(pid=124);tray.create_time.return_value=100;tray.status.return_value='running'
            tray.cmdline.return_value=['RobloxPlayer','-launchToTray'];tray.environ.return_value=actual.environ.return_value
            clock=[0]
            def now():clock[0]+=.5;return clock[0]
            with patch.object(launcher,'ROOT',root),patch.object(launcher.sys,'platform','darwin'), \
                 patch.object(launcher.time,'time',return_value=100), \
                 patch.object(launcher.time,'monotonic',side_effect=now),patch.object(launcher.time,'sleep'), \
                 patch.object(launcher,'matching_players',return_value=[actual,tray]), \
                 patch.object(launcher.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run:
                self.assertIs(launcher.launch_player(executable),actual)
                command=run.call_args.args[0]
                self.assertIn(str(root/'Roblox Test.app'),command)
                self.assertIn('SSLKEYLOGFILE='+str(root/'diagnostics/roblox-tls.keys'),command)
                self.assertNotIn('--args',command)

    def test_game_capture_leaves_dns_layer_and_packets_untouched(self):
        relay=object.__new__(Relay);relay.connection_processes={}
        relay.game_capture=object();relay.game_skins=None
        context=SimpleNamespace(client=SimpleNamespace(transport_protocol='udp',peername=('127.0.0.1',1234)),
            server=SimpleNamespace(address=('127.0.0.1',53)))
        data=SimpleNamespace(context=context,layer='original')
        relay.next_layer(data)
        self.assertEqual(data.layer,'original')
        with tempfile.TemporaryDirectory() as directory:
            capture=GameCapture(directory)
            # This valid DNS-looking ID would otherwise match the generic
            # short-header QUIC discriminator.
            packet=b'\x44\x01'+bytes(30)
            self.assertTrue(capture.matches(packet))
            flow=SimpleNamespace(server_conn=SimpleNamespace(address=('127.0.0.1',53)))
            message=SimpleNamespace(content=packet,from_client=True,timestamp=0)
            capture.record(flow,message)
            self.assertEqual(message.content,packet)
            self.assertFalse((capture.root/'packets.hex').exists())

    def test_game_mode_expands_required_flags_and_preserves_paths_with_spaces(self):
        with patch.object(launcher, 'ROOT', Path('/tmp/project with spaces')):
            command = launcher.relay_command(arguments(local_game_skins=True))
        self.assertIn(str(Path('/tmp/project with spaces')/'session_currency_proxy.py'), command)
        for flag in ('--simulate-inventory', '--capture-game-udp', '--capture-avatar-assets', '--local-game-skins'):
            self.assertIn(flag, command)
        with self.assertRaises(ValueError):
            launcher.relay_command(arguments(observe_avatar=True, local_game_skins=True))

    def test_dry_run_does_not_stop_spawn_or_create_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(launcher, 'ROOT', root), \
                 patch.object(launcher, 'check', return_value={'http_ready': True, 'game_tools_ready': True}), \
                 patch.object(launcher, 'stop_helpers') as stop, \
                 patch.object(launcher.subprocess, 'Popen') as spawn, \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(launcher.start(arguments(dry_run=True)), 0)
                stop.assert_not_called()
                spawn.assert_not_called()
            self.assertEqual(list(root.iterdir()), [])

    def test_genuine_purchase_capture_preserves_traffic_and_rejects_simulation(self):
        command=launcher.relay_command(arguments(capture_purchases=True))
        self.assertIn('--capture-purchases',command)
        self.assertNotIn('--edit',command)
        with self.assertRaises(ValueError):
            launcher.relay_command(arguments(capture_purchases=True,simulate_inventory=True))

    def test_readiness_wait_is_bounded_and_reports_early_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'session-relay.stdout.log').write_text('[STARTING]\n')
            process = Mock()
            process.poll.return_value = None
            with patch.object(launcher, 'ROOT', root), \
                 patch.object(launcher.time, 'monotonic', side_effect=[0, 0, 2]), \
                 patch.object(launcher.time, 'sleep'), \
                 patch.object(launcher.sys, 'platform', 'win32'):
                with self.assertRaisesRegex(TimeoutError, 'Windows UAC.*windows-redirector.exe'):
                    launcher.wait_ready(process, 1)
            process.poll.return_value = 1
            with self.assertRaisesRegex(RuntimeError, 'exited'):
                launcher.wait_ready(process, 1)

    def test_start_failure_cleans_helpers_before_touching_player(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(launcher, 'ROOT', Path(directory)), \
                 patch.object(launcher, 'check', return_value={'http_ready': True, 'player': '/Applications/Roblox.app/Contents/MacOS/RobloxPlayer'}), \
                 patch.object(launcher, 'stop_helpers') as stop, \
                 patch.object(launcher, 'spawn_helper'), \
                 patch.object(launcher, 'wait_ready', side_effect=TimeoutError('not ready')), \
                 patch.object(launcher, 'matching_players') as players:
                with self.assertRaises(TimeoutError):
                    launcher.start(arguments())
                self.assertEqual(stop.call_count, 2)
                players.assert_not_called()

    def test_stale_pid_from_another_workspace_cannot_stop_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'session-relay.pid').write_text('42')
            process = Mock()
            process.cmdline.return_value = ['python', '/different/workspace/session_currency_proxy.py']
            with patch.object(runtime.psutil, 'Process', return_value=process):
                self.assertIsNone(runtime.project_process(42, 'session_currency_proxy.py', root))
                process.cmdline.return_value = ['python', 'session_currency_proxy.py']
                process.cwd.return_value = str(root)
                self.assertIs(runtime.project_process(42, 'session_currency_proxy.py', root), process)

    def test_shutdown_escalates_once_with_bounded_waits(self):
        process = Mock()
        process.wait.side_effect = [psutil.TimeoutExpired(2), None]
        runtime.stop_process(process, timeout=2)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()
        self.assertEqual([call.kwargs['timeout'] for call in process.wait.call_args_list], [2, 2])

    def test_player_app_override_is_resolved_without_windows_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / 'Roblox Test.app'
            binary = app / 'Contents/MacOS/RobloxPlayer'
            binary.parent.mkdir(parents=True)
            binary.write_text('fixture')
            binary.chmod(0o755)
            self.assertEqual(runtime.find_player(app, platform='darwin'), binary.resolve())

    def test_relay_ready_marker_waits_for_running_hook(self):
        relay = object.__new__(Relay)
        relay.edit = relay.simulate_purchases = relay.capture_purchases = False
        relay.inventory = None
        relay.balance_display = SimpleNamespace(settings=SimpleNamespace(read=lambda: {}))
        async def verify():
            with contextlib.redirect_stdout(io.StringIO()) as output:
                await relay.running()
                relay.done()
            self.assertIn('[READY]', output.getvalue())
            with contextlib.suppress(asyncio.CancelledError):
                await relay.webview_task
        asyncio.run(verify())


class GamePortTests(unittest.TestCase):
    def test_receive_rewrite_authenticates_and_respects_peer_and_direction(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            capture=root/'diagnostics/game-udp/session';capture.mkdir(parents=True)
            secret=b's'*48
            keyfile=capture/'quic-session.keys'
            keyfile.write_text('SERVER_TRAFFIC_SECRET_0 '+'aa'*32+' '+secret.hex()+'\n')
            addition=b'\xc3\x02\x00'
            plan={'enabled':True,'client_random':'aa'*32,'keys_file':str(keyfile),
                  'payload_hex':addition.hex(),'added_accessories':[],
                  'expected_packet_numbers':{'False':0},'server_cid_length':20,
                  'peer':['127.0.0.1',53640]}
            (root/'diagnostics/game-skin-plan.json').write_text(json.dumps(plan))
            sender=CryptoPair();sender.send.setup(cipher_suite=CipherSuite.AES_256_GCM_SHA384,secret=secret,version=1)
            inner=b'\x05\x00\x00\xc3\x00'
            plaintext=b'\x31'+game_skin_relay.vint(len(inner))+inner+bytes(40)
            packet=sender.send.encrypt_packet(b'\x43'+b'd'*20+bytes(4),plaintext,0)
            flow=SimpleNamespace(server_conn=SimpleNamespace(address=('127.0.0.1',53640)))
            with patch.object(game_skin_relay,'ROOT',root):
                relay=game_skin_relay.GameSkinRelay()
                self.assertEqual(relay.process(flow,SimpleNamespace(content=packet,from_client=True)),packet)
                wrong=SimpleNamespace(server_conn=SimpleNamespace(address=('127.0.0.1',9999)))
                self.assertEqual(relay.process(wrong,SimpleNamespace(content=packet,from_client=False)),packet)
                changed=relay.process(flow,SimpleNamespace(content=packet,from_client=False))
                self.assertNotEqual(changed,packet)
                receiver=CryptoPair();receiver.recv.setup(cipher_suite=CipherSuite.AES_256_GCM_SHA384,secret=secret,version=1)
                _,decoded,pn=receiver.decrypt_packet(changed,21,0)
                self.assertEqual(pn,0)
                self.assertIn(addition,decoded)
                self.assertTrue(relay.sent)
                self.assertEqual(relay.process(flow,SimpleNamespace(content=packet,from_client=False)),packet)

    def test_direct_and_wrapped_quic_create_independent_session_markers(self):
        crypto = CryptoPair()
        crypto.setup_initial(cid=b'd' * 8, is_client=True, version=1)
        builder = QuicPacketBuilder(host_cid=b's' * 8, peer_cid=b'd' * 8,
                                   version=1, is_client=True, max_datagram_size=1200)
        builder.start_packet(QuicPacketType.INITIAL, crypto)
        builder.start_frame(QuicFrameType.PING)
        packet = builder.flush()[0][0]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture = GameCapture(root)
            for identifier, content in (('direct', packet), ('wrapped', b'\x01\0\0\x04' + packet)):
                flow = SimpleNamespace(client_conn=SimpleNamespace(id=identifier),
                                       server_conn=SimpleNamespace(address=('127.0.0.1', 53640)))
                capture.record(flow, SimpleNamespace(content=content, from_client=True, timestamp=1))
            self.assertEqual(set(capture.sessions), {'direct', 'wrapped'})
            envelopes = set()
            for child in capture.sessions.values():
                envelopes.add(json.loads((child.root / 'game-session-marker.json').read_text())['transport_envelope'])
                self.assertTrue((child.root / 'packets.hex').exists())
            self.assertEqual(envelopes, {'direct_quic', 'rupp'})

    def test_symlinked_diagnostics_accepts_own_keys_and_rejects_external_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            actual = root / 'New folder'
            actual.mkdir()
            try:
                (root / 'diagnostics').symlink_to(actual, target_is_directory=True)
            except OSError as error:
                self.skipTest(f'Directory symlinks are unavailable: {error}')
            capture = actual / 'game-udp/session'
            capture.mkdir(parents=True)
            keyfile = capture / 'quic-session.keys'
            keyfile.write_text('SERVER_TRAFFIC_SECRET_0 ' + 'aa' * 32 + ' ' + '11' * 48 + '\n')
            plan = {'enabled': True, 'client_random': 'aa' * 32, 'keys_file': str(keyfile),
                    'payload_hex': 'c300', 'added_accessories': [], 'expected_packet_numbers': {'False': 1}}
            planpath = actual / 'game-skin-plan.json'
            planpath.write_text(json.dumps(plan))
            with patch.object(game_skin_relay, 'ROOT', root):
                relay = game_skin_relay.GameSkinRelay()
                self.assertTrue(relay.load())
                # Disabling clears cryptographic context and identity so a later
                # identical valid plan can be loaded completely again.
                planpath.write_text('{"enabled":false}')
                self.assertFalse(relay.load())
                self.assertEqual(relay.contexts, {})
                planpath.write_text(json.dumps(plan))
                self.assertTrue(relay.load())
                plan['keys_file'] = str(root / 'unrelated.keys')
                plan['payload_hex'] = 'c30100'
                planpath.write_text(json.dumps(plan))
                with self.assertRaisesRegex(ValueError, 'outside'):
                    relay.load()

    def test_partial_session_log_without_global_log_is_readable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            local = root / 'local.keys'
            local.write_text('CLIENT_TRAFFIC_SECRET_0 ' + 'aa' * 32 + ' ' + '11' * 48 + '\n')
            text, source = decode_game_quic.keylog_for_session('aa' * 32, local, root / 'missing.keys')
            self.assertIn('CLIENT_TRAFFIC_SECRET_0', text)
            self.assertEqual(source, 'global_and_session_files')

    def test_mac_preparation_does_not_import_or_use_windows_memory_probe(self):
        with patch.object(prepare_game_skin_test.sys, 'platform', 'darwin'):
            with self.assertRaisesRegex(ValueError, 'same-session QUIC keys'):
                prepare_game_skin_test.probe(123)

    def test_watcher_exits_when_original_player_exits(self):
        process = Mock()
        process.create_time.return_value = 123
        process.is_running.return_value = False
        with patch.object(auto_game_skins.psutil, 'Process', return_value=process), \
             patch.object(auto_game_skins, 'prepare') as prepare, \
             contextlib.redirect_stdout(io.StringIO()):
            auto_game_skins.watch(42)
            prepare.assert_not_called()


if __name__ == '__main__':
    unittest.main()
