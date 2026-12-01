"""Public GET-only catalog thumbnail cache; never used by transaction execution."""
import io
import json
import os
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image


def thumbnail(root, item_id, kind='Asset'):
    if type(item_id) is not int or item_id <= 0 or kind not in ('Asset', 'Bundle'):
        raise ValueError('Invalid thumbnail item')
    path = Path(root) / 'item-thumbnails' / f'{kind.lower()}-{item_id}.png'
    if path.exists():
        with Image.open(path) as image:
            image.verify()
        return path
    route = f'assets?assetIds={item_id}' if kind == 'Asset' else f'bundles/thumbnails?bundleIds={item_id}'
    request = urllib.request.Request(f'https://thumbnails.roblox.com/v1/{route}&size=420x420&format=Png&isCircular=false',
                                     headers={'User-Agent': 'XMODZ-Local-Viewer/1.0', 'Accept': 'application/json'})
    with urllib.request.urlopen(request, timeout=6) as response:
        details = json.loads(response.read(256_000))
    rows = details.get('data', []) if isinstance(details, dict) else []
    row = next((r for r in rows if isinstance(r, dict) and r.get('targetId') == item_id
                and r.get('state') == 'Completed'), {})
    url = row.get('imageUrl', '')
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not (parsed.hostname or '').endswith('.rbxcdn.com'):
        raise ValueError('The public item thumbnail is unavailable.')
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'XMODZ-Local-Viewer/1.0'}), timeout=6) as response:
        if not (urlsplit(response.geturl()).hostname or '').endswith('.rbxcdn.com'):
            raise ValueError('Unexpected thumbnail destination')
        payload = response.read(4_000_001)
    if len(payload) > 4_000_000:
        raise ValueError('Thumbnail exceeds the local preview limit.')
    with Image.open(io.BytesIO(payload)) as image:
        if image.width > 2048 or image.height > 2048:
            raise ValueError('Thumbnail dimensions exceed the local preview limit.')
        converted = image.convert('RGBA')
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.png', delete=False) as stream:
            temporary = Path(stream.name)
        converted.save(temporary, format='PNG')
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path
