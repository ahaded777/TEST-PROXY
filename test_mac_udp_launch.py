"""POSIX child-signal tests; never launch Roblox or intercept networking."""
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch

import roblox_launcher as launcher


@unittest.skipUnless(hasattr(signal, 'SIGPIPE'), 'POSIX signal inheritance requires SIGPIPE')
class MacUDPLaunchTests(unittest.TestCase):
    @unittest.skipIf(sys.platform=='win32','POSIX signal inheritance')
    def test_ignored_sigpipe_survives_exec_when_restore_is_disabled(self):
        if signal.getsignal(signal.SIGPIPE)!=signal.SIG_IGN:self.skipTest('Parent does not ignore SIGPIPE')
        child=['/bin/sh','-c','kill -PIPE $$; exit 0']
        restored=subprocess.run(child,restore_signals=True,capture_output=True,timeout=3)
        preserved=subprocess.run(child,restore_signals=False,capture_output=True,timeout=3)
        self.assertEqual(restored.returncode,-signal.SIGPIPE)
        self.assertEqual(preserved.returncode,0)

    def test_udp_launch_is_direct_scoped_and_keeps_ignored_sigpipe(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);binary=root/'Roblox.app/Contents/MacOS/RobloxPlayer'
            process=Mock(pid=123);process.poll.return_value=None
            ticks=[0]
            def now():ticks[0]+=.5;return ticks[0]
            with patch.object(launcher,'ROOT',root),patch.object(launcher.sys,'platform','darwin'), \
                 patch.object(launcher.signal,'getsignal',return_value=signal.SIG_IGN), \
                 patch.object(launcher.time,'monotonic',side_effect=now),patch.object(launcher.time,'sleep'), \
                 patch.object(launcher.subprocess,'Popen',return_value=process) as spawn, \
                 patch.object(launcher.subprocess,'run') as open_app:
                self.assertIs(launcher.launch_player(binary,udp_mode=True),process)
                self.assertEqual(spawn.call_args.args[0],[str(binary)])
                self.assertIs(spawn.call_args.kwargs['restore_signals'],False)
                self.assertEqual(spawn.call_args.kwargs['env']['SSLKEYLOGFILE'],str(root/'diagnostics/roblox-tls.keys'))
                open_app.assert_not_called()

    def test_udp_startup_exit_is_reported_instead_of_returning_ready(self):
        process=Mock();process.poll.return_value=-signal.SIGPIPE
        with patch.object(launcher.sys,'platform','darwin'), \
             patch.object(launcher.signal,'getsignal',return_value=signal.SIG_IGN), \
             patch.object(launcher.subprocess,'Popen',return_value=process):
            with self.assertRaisesRegex(RuntimeError,'code -13'):
                launcher.launch_player(Path('/Applications/Roblox.app/Contents/MacOS/RobloxPlayer'),udp_mode=True)


if __name__=='__main__':unittest.main()
