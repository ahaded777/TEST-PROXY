import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from game_capture_index import session_markers,modified_since


class CaptureIndexTests(unittest.TestCase):
    def test_unchanged_history_does_not_restat_every_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for i in range(20):
                path=root/'game-udp'/str(i)/'game-session-marker.json';path.parent.mkdir(parents=True);path.write_text('{}')
            original=Path.is_file;clock=[0.]
            with patch('game_capture_index.time.monotonic',side_effect=lambda:clock[0]), \
                 patch.object(Path,'is_file',autospec=True,side_effect=original) as stat:
                self.assertEqual(len(session_markers(root)),20);self.assertEqual(stat.call_count,20)
                clock[0]=1
                self.assertEqual(len(session_markers(root)),20);self.assertEqual(stat.call_count,20)
                clock[0]=11
                self.assertEqual(len(session_markers(root)),20);self.assertEqual(stat.call_count,40)

    def test_new_capture_appears_within_the_polling_interval(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);base=root/'game-udp';base.mkdir()
            clock=[0.]
            with patch('game_capture_index.time.monotonic',side_effect=lambda:clock[0]):
                self.assertEqual(session_markers(root),[])
                marker=base/'new/game-session-marker.json';marker.parent.mkdir();marker.write_text('{}');clock[0]=.5
                self.assertEqual(session_markers(root),[marker])
            marker.unlink()
            self.assertFalse(modified_since(marker,0))
            self.assertEqual(session_markers(root,refresh=True),[])

    def test_late_marker_in_existing_folder_is_discovered(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);folder=root/'game-udp/late';folder.mkdir(parents=True);clock=[0.]
            with patch('game_capture_index.time.monotonic',side_effect=lambda:clock[0]):
                self.assertEqual(session_markers(root),[])
                marker=folder/'game-session-marker.json';marker.write_text('{}');clock[0]=1
                self.assertEqual(session_markers(root),[marker])
