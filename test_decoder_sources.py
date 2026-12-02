import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from decoder_sources import decoder_sources


class DecoderSourceTests(unittest.TestCase):
    def tree(self, root, marker):
        target = root / marker
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('')

    def test_transferred_source_is_found_without_copying_diagnostics(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            root = Path(directory)
            transfer = root / 'New folder/udp-research'
            self.tree(transfer, 'modern-decoder/src/core/state.py')
            self.tree(transfer, 'decoder/python/rbxraknet/__init__.py')
            sources = decoder_sources(root, root / 'private')
            self.assertEqual(sources['modern_decoder'], transfer / 'modern-decoder/src')
            self.assertEqual(sources['legacy_decoder'], transfer / 'decoder/python')
            self.assertFalse((root / 'private').exists())

    def test_explicit_missing_override_does_not_use_unrequested_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.tree(root / 'New folder/udp-research', 'modern-decoder/src/core/state.py')
            with patch.dict(os.environ, {'XMODZ_DECODER_ROOT': str(root / 'missing')}):
                self.assertEqual(decoder_sources(root, root),
                                 {'modern_decoder': None, 'legacy_decoder': None})

    def test_canonical_sources_take_precedence(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            root = Path(directory)
            for base in (root / 'private/udp-research', root / 'New folder/udp-research'):
                self.tree(base, 'modern-decoder/src/core/state.py')
            self.assertEqual(decoder_sources(root, root / 'private')['modern_decoder'],
                             root / 'private/udp-research/modern-decoder/src')
