"""Shared runtime paths for source checkouts and packaged Windows builds."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path


def project_root() -> Path:
    """Return the writable application folder, not a caller's working directory."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_root() -> Path:
    """Return the folder containing bundled resources or source files."""
    if getattr(sys, 'frozen', False):
        bundled = getattr(sys, '_MEIPASS', None)
        if bundled:
            return Path(bundled).resolve()
    return Path(__file__).resolve().parent


def diagnostics_root() -> Path:
    """Resolve shared writable state, preserving the source-tree layout in development."""
    override = os.environ.get('XMODZ_DIAGNOSTICS_DIR')
    if override:
        return Path(override).expanduser().resolve()
    if not getattr(sys, 'frozen', False):
        return project_root() / 'diagnostics'

    local_app_data = os.environ.get('LOCALAPPDATA')
    if local_app_data:
        target = Path(local_app_data).expanduser() / 'XMODZ' / 'diagnostics'
    else:
        target = Path.home() / 'AppData' / 'Local' / 'XMODZ' / 'diagnostics'
    target = target.resolve()
    _migrate_legacy_state(project_root() / 'diagnostics', target)
    return target


_MIGRATION_FILES = (
    'local-inventory.json', 'local-headshots.json', 'local-startup-modal.json',
    'local-startup-notice.json', 'local-cosmetic-previews.json',
    'local-profile-badges.json', 'local-theme.json',
    'local-robux-display.json',
)
_MIGRATION_DIRS = ('avatar-models', 'headshot-render')
_MIGRATED: set[tuple[str, str]] = set()


def _migrate_legacy_state(source: Path, target: Path) -> None:
    """Copy known local settings and render caches once; never remove or overwrite source data."""
    key = (str(source.resolve()), str(target.resolve()))
    if key in _MIGRATED or source.resolve() == target.resolve() or not source.is_dir():
        return
    target.mkdir(parents=True, exist_ok=True)
    for name in _MIGRATION_FILES:
        old, new = source / name, target / name
        if old.is_file() and not new.exists():
            _copy_file_atomically(old, new)
    for name in _MIGRATION_DIRS:
        old, new = source / name, target / name
        if old.is_dir():
            _copy_tree_without_overwrite(old, new)
    _MIGRATED.add(key)


def _copy_file_atomically(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=target.name + '.',
                                        suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
        shutil.copy2(source, temporary)
        try:
            os.link(temporary, target)
        except FileExistsError:
            pass
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def _copy_tree_without_overwrite(source: Path, target: Path) -> None:
    for item in source.iterdir():
        destination = target / item.name
        if item.is_dir():
            _copy_tree_without_overwrite(item, destination)
        elif item.is_file() and not destination.exists():
            _copy_file_atomically(item, destination)
