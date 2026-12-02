"""Locate separately supplied research source without copying private diagnostics."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from xmodz_paths import diagnostics_root, project_root

_MARKERS = {
    'modern_decoder': Path('modern-decoder/src/core/state.py'),
    'legacy_decoder': Path('decoder/python/rbxraknet/__init__.py'),
}
_SOURCE_DIRS = {
    'modern_decoder': Path('modern-decoder/src'),
    'legacy_decoder': Path('decoder/python'),
}


def decoder_sources(root: Path | None = None, data_root: Path | None = None) -> dict[str, Path | None]:
    root = Path(root) if root is not None else project_root()
    data_root = Path(data_root) if data_root is not None else diagnostics_root()
    override = os.environ.get('XMODZ_DECODER_ROOT')
    # An explicit override must not silently fall back to a different source tree.
    candidates = [Path(override).expanduser().resolve()] if override else [
        data_root / 'udp-research', root / 'New folder' / 'udp-research',
    ]
    return {name: next((base / _SOURCE_DIRS[name] for base in candidates
                        if (base / marker).is_file()), None)
            for name, marker in _MARKERS.items()}


def activate_decoder(name: str) -> Path:
    sources = decoder_sources()
    if name not in sources:
        raise ValueError(f'Unknown research decoder: {name}')
    source = sources[name]
    if source is None:
        raise ImportError(f'{name} source is missing. Set XMODZ_DECODER_ROOT to the '
                          'parent of modern-decoder and decoder; do not copy private captures.')
    value = str(source)
    if value not in sys.path:
        sys.path.insert(0, value)
    return source
