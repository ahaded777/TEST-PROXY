import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import psutil
from xmodz_process_status import script_status


class ProcessStatusTests(unittest.TestCase):
    def test_missing_and_malformed_pid_files_are_not_reported_as_running(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pid_file = root / 'session-relay.pid'
            self.assertEqual(script_status(root, pid_file, 'session_currency_proxy.py')['state'], 'no_pid_record')
            pid_file.write_text('not-a-pid', encoding='ascii')
            self.assertEqual(script_status(root, pid_file, 'session_currency_proxy.py')['state'], 'invalid_pid')

    def test_missing_process_is_reported_as_stale(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pid_file = root / 'session-relay.pid'
            pid_file.write_text('1234', encoding='ascii')
            with patch('xmodz_process_status.psutil.Process', side_effect=psutil.NoSuchProcess(1234)):
                self.assertEqual(script_status(root, pid_file, 'session_currency_proxy.py')['state'], 'stale_pid')

    def test_utf16_pid_file_from_windows_powershell_is_supported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pid_file = root / 'session-relay.pid'
            pid_file.write_text('1234', encoding='utf-16')
            process = Mock()
            process.cmdline.return_value = ['python.exe', 'session_currency_proxy.py']
            process.cwd.return_value = directory
            with patch('xmodz_process_status.psutil.Process', return_value=process):
                self.assertEqual(script_status(root, pid_file, 'session_currency_proxy.py')['state'], 'running')

    def test_running_requires_matching_script_and_project_working_directory(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as other:
            root = Path(directory)
            pid_file = root / 'session-relay.pid'
            pid_file.write_text('1234', encoding='ascii')
            process = Mock()
            process.cmdline.return_value = ['python.exe', '-u', 'session_currency_proxy.py']
            process.cwd.return_value = directory
            with patch('xmodz_process_status.psutil.Process', return_value=process):
                self.assertEqual(script_status(root, pid_file, 'session_currency_proxy.py')['state'], 'running')
                process.cwd.return_value = other
                self.assertEqual(script_status(root, pid_file, 'session_currency_proxy.py')['state'], 'identity_mismatch')

    def test_access_denied_is_unverifiable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pid_file = root / 'session-relay.pid'
            pid_file.write_text('1234', encoding='ascii')
            process = Mock()
            process.cmdline.side_effect = psutil.AccessDenied(1234)
            with patch('xmodz_process_status.psutil.Process', return_value=process):
                self.assertEqual(script_status(root, pid_file, 'session_currency_proxy.py')['state'], 'unverifiable')

    def test_missing_optional_psutil_does_not_claim_process_is_running(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pid_file = root / 'session-relay.pid'
            pid_file.write_text('1234', encoding='ascii')
            with patch('xmodz_process_status.psutil', None):
                status = script_status(root, pid_file, 'session_currency_proxy.py')
            self.assertEqual(status['state'], 'unverifiable')


if __name__ == '__main__':
    unittest.main()
