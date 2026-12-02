"""Read-only comparison and manual handoff of the existing lobby selection.

This module never equips items, purchases assets, or changes a live character.
The public V4 avatar endpoint is documented in Roblox's Avatars API reference.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import tempfile
import urllib.error
import urllib.request

import avatar_model
from xmodz_paths import diagnostics_root

AVATAR_EDITOR_URL = 'https://www.roblox.com/my/avatar'
MAX_RESPONSE = 2 * 1024 * 1024


def _identifier(value):
    if type(value) is int and 0 < value < 2**53:
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return _identifier(int(value))
    raise ValueError('An avatar asset or account ID is invalid.')


def _numeric(value):
    return type(value) in (int, float) and math.isfinite(value)


def read_state(path):
    state = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(state, dict):
        raise ValueError('The local inventory must be a JSON object.')
    _identifier(state.get('activeUserId'))
    for key in ('localAvatars', 'avatarBaselines'):
        if key in state and not isinstance(state[key], dict):
            raise ValueError('The local avatar state is invalid.')
    return state


def cosmetic_model(model):
    """Allow-list cosmetic fields; never export arbitrary inventory metadata."""
    model = avatar_model.canonical(model)
    if not isinstance(model.get('assets'), list):
        raise ValueError('The avatar response has no asset list.')
    result = {'assets': []}
    for row in model['assets']:
        if not isinstance(row, dict):
            raise ValueError('An avatar asset is invalid.')
        item = {'id': _identifier(row.get('id'))}
        kind = row.get('assetType')
        kind_id = kind.get('id') if isinstance(kind, dict) else kind
        if kind_id is not None:
            item['assetType'] = {'id': _identifier(kind_id)}
        # Names are display labels, never API parameters or execution inputs.
        item['name'] = ' '.join(str(row.get('name', f"Asset {item['id']}")).split())[:128]
        meta = row.get('meta')
        if isinstance(meta, dict):
            safe = {}
            for key in ('order', 'puffiness', 'version'):
                if _numeric(meta.get(key)):
                    safe[key] = meta[key]
            for key in ('position', 'rotation', 'scale'):
                value = meta.get(key)
                if isinstance(value, list) and len(value) == 3 and all(_numeric(n) for n in value):
                    safe[key] = list(value)
            if safe:
                item['meta'] = safe
        result['assets'].append(item)
    rig = model.get('playerAvatarType')
    if rig is not None:
        if rig not in ('R6', 'R15'):
            raise ValueError('The avatar rig is not R6 or R15.')
        result['playerAvatarType'] = rig
    if 'scales' in model:
        scales = model['scales']
        if not isinstance(scales, dict):
            raise ValueError('Avatar scales are invalid.')
        result['scales'] = {}
        for key in ('height', 'width', 'head', 'depth', 'proportion', 'bodyType'):
            if key not in scales:
                continue
            value = scales[key]
            try:
                # Existing lobby requests store scales as decimal strings too.
                normalized = float(value)
            except (ValueError, TypeError, OverflowError):
                raise ValueError('Avatar scales are invalid.') from None
            if isinstance(value, bool) or not math.isfinite(normalized) or normalized < 0:
                raise ValueError('Avatar scales are invalid.')
            result['scales'][key] = normalized
    if 'bodyColors' in model:
        colors = model['bodyColors']
        if not isinstance(colors, dict):
            raise ValueError('Avatar body colors are invalid.')
        result['bodyColors'] = {key: value for key, value in colors.items()
            if key in avatar_model.COLOR_KEYS and (
                type(value) is int or isinstance(value, str) and re.fullmatch(r'[0-9a-fA-F]{6}', value))}
    return result


def fetch_platform_avatar(user_id):
    """One bounded public GET, without cookies or account-avatar mutations."""
    user_id = _identifier(user_id)
    url = f'https://avatar.roblox.com/v4/avatar/users/{user_id}?selectionTypes=AvatarModel'
    request = urllib.request.Request(url, headers={'Accept': 'application/json'}, method='GET')
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ValueError('The avatar response exceeds the size limit.')
        payload = json.loads(raw)
        if not isinstance(payload, dict) or not isinstance(payload.get('avatarModel'), dict):
            raise ValueError('Roblox returned an unsupported avatar response.')
        model = cosmetic_model(payload['avatarModel'])
    except urllib.error.HTTPError as error:
        raise ValueError(f'Roblox avatar lookup returned HTTP {error.code}; retry later.') from None
    except (urllib.error.URLError, OSError):
        raise ValueError('Roblox avatar lookup is unavailable; the local selection is unchanged.') from None
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError('Roblox avatar lookup returned invalid JSON.') from None
    return {'userId': user_id, 'avatarModel': model,
            'checkedUtc': datetime.now(timezone.utc).isoformat()}


def _signature(model, field):
    if field != 'assets':
        return model.get(field)
    return sorted((json.dumps({k: v for k, v in item.items() if k != 'name'}, sort_keys=True)
                   for item in model['assets']))


def build_report(state, observation=None):
    if not isinstance(state, dict):
        raise ValueError('The local inventory must be a JSON object.')
    uid = _identifier(state.get('activeUserId'))
    selection = state.get('localAvatars', {}).get(str(uid))
    if not isinstance(selection, dict):
        raise ValueError('Select an outfit in the existing lobby before opening the handoff.')
    selected = cosmetic_model(selection)
    reference = None
    source = 'unavailable'
    checked = None
    if observation is not None:
        if observation.get('userId') != uid:
            raise ValueError('The account changed during the lookup; refresh the handoff.')
        reference = cosmetic_model(observation['avatarModel'])
        source = 'public_platform_avatar'
        checked = observation['checkedUtc']
    else:
        baseline = state.get('avatarBaselines', {}).get(str(uid), {}).get('avatarModel')
        if isinstance(baseline, dict) and isinstance(baseline.get('assets'), list):
            reference = cosmetic_model(baseline)
            source = 'cached_upstream_response_freshness_unknown'
    fields = {}
    for field in ('assets', 'playerAvatarType', 'scales', 'bodyColors'):
        fields[field] = ('unknown' if reference is None or field not in selected or field not in reference
                         else 'matches' if _signature(selected, field) == _signature(reference, field)
                         else 'differs')
    selected_ids = {a['id'] for a in selected['assets']}
    reference_ids = {a['id'] for a in reference['assets']} if reference is not None else None
    return {'format': 'xmodz-outfit-handoff', 'version': 1, 'referenceSource': source,
        'checkedUtc': checked, 'selectedAvatar': selected, 'referenceAvatar': reference,
        'comparison': fields,
        'selectedOnlyAssetIds': sorted(selected_ids - reference_ids) if reference_ids is not None else None,
        'referenceOnlyAssetIds': sorted(reference_ids - selected_ids) if reference_ids is not None else None,
        'assetLinks': [{'id': a['id'], 'url': f"https://www.roblox.com/catalog/{a['id']}"}
                       for a in selected['assets']],
        'avatarEditorUrl': AVATAR_EDITOR_URL,
        'ownershipChecked': False, 'accountAvatarChanged': False,
        'liveCharacterInspected': False, 'liveAppearanceVerified': False,
        'universalLocalOverrideSupported': False}


def checklist(report):
    """Human-readable manual workflow, also used in the existing desktop."""
    lines = ['Lobby to live game: manual handoff', '',
        'This checklist does not apply an outfit inside a game.',
        'The lobby selection remains local. Account-avatar changes are normally visible to other players.',
        '', f"Reference: {report['referenceSource']}",
        f"Lookup time (UTC): {report['checkedUtc'] or 'unknown; cached evidence only'}", '',
        'Selected appearance compared with reference:']
    lines.extend(f'  {key}: {value}' for key, value in report['comparison'].items())
    lines += ['', 'Ownership has not been checked. Local purchases do not grant Roblox items.',
        'Selected assets (open Roblox to check availability and equip items you own):']
    lines.extend(f"  {row['id']}: {row['url']}" for row in report['assetLinks'])
    lines += ['', 'To use the normal Roblox avatar in supported games:',
        '1. Keep your existing local outfit saved. Export it with Export avatar JSON if desired.',
        '2. Stop this project\'s simulation proxy using Settings, then reopen Roblox normally.',
        f'3. Open {AVATAR_EDITOR_URL} in your browser. Check that the intended account is signed in.',
        '4. Manually equip the available items you own and set the desired body, colors and scales.',
        '5. Refresh this handoff to compare the saved platform appearance with the local selection.',
        '6. Join a game that uses account avatars, or use Switch Avatar in its Roblox menu if available.',
        '7. Test respawn and teleport separately; destination games may impose different avatar rules.',
        '', 'A matching API response is not proof of live rendering or local-only visibility.',
        'For private full outfits, the experience must provide its own client cosmetic feature.']
    return '\n'.join(lines) + '\n'


def write_report(path, report, inventory_path):
    destination = Path(path)
    if destination.resolve() == Path(inventory_path).resolve():
        raise ValueError('Choose an export file other than the local inventory.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=destination.parent,
                                        suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(report, indent=2, allow_nan=False) + '\n'
                         if destination.suffix.lower() == '.json' else checklist(report))
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return str(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory', type=Path, default=diagnostics_root() / 'local-inventory.json')
    parser.add_argument('--refresh', action='store_true', help='Read the saved avatar using the public Roblox API')
    parser.add_argument('--output', type=Path, help='Export a JSON report or text checklist')
    args = parser.parse_args()
    try:
        state = read_state(args.inventory)
        observation = fetch_platform_avatar(state.get('activeUserId')) if args.refresh else None
        # Re-read after the request so an account switch cannot mix selections.
        state = read_state(args.inventory)
        report = build_report(state, observation)
        if args.output:
            write_report(args.output, report, args.inventory)
        print(checklist(report))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'Handoff unavailable: {error}\n')


if __name__ == '__main__':
    main()
