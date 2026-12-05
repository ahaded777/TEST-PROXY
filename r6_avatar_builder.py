"""Dedicated R6 avatar builder, rig validator, and controlled-experience exporter.

Constructs a valid 6-part R6 rig (Head, Torso, Left Arm, Right Arm, Left Leg,
Right Leg + HumanoidRootPart + 6 R6 Motor6D joints), resolves compatible R6
CharacterMesh/clothing/face/accessory assets, filters incompatible R15-only
assets without modifying the original outfit, and exports a playable R6 Studio
experience powered by Roblox's supported HumanoidDescription APIs.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import avatar_model
from body_assets import BODY_TYPES, R6_ENUM, asset_type, describe, validate_selection
from read_avatar_model import read_model

ROOT = Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

R6_BODY_PARTS = ('Head', 'Torso', 'Left Arm', 'Right Arm', 'Left Leg', 'Right Leg')
R6_ALL_PARTS = ('HumanoidRootPart',) + R6_BODY_PARTS
R6_PART_SIZES = {
    'HumanoidRootPart': [2.0, 2.0, 1.0],
    'Head': [2.0, 1.0, 1.0],
    'Torso': [2.0, 2.0, 1.0],
    'Left Arm': [1.0, 2.0, 1.0],
    'Right Arm': [1.0, 2.0, 1.0],
    'Left Leg': [1.0, 2.0, 1.0],
    'Right Leg': [1.0, 2.0, 1.0],
}
R6_JOINTS = (
    ('RootJoint', 'HumanoidRootPart', 'Torso'),
    ('Neck', 'Torso', 'Head'),
    ('Left Shoulder', 'Torso', 'Left Arm'),
    ('Right Shoulder', 'Torso', 'Right Arm'),
    ('Left Hip', 'Torso', 'Left Leg'),
    ('Right Hip', 'Torso', 'Right Leg'),
)
R6_ATTACHMENTS = {
    'HumanoidRootPart': ('RootAttachment',),
    'Head': ('FaceCenterAttachment', 'FaceFrontAttachment', 'HairAttachment', 'HatAttachment'),
    'Torso': (
        'BodyBackAttachment', 'BodyFrontAttachment', 'LeftCollarAttachment',
        'NeckAttachment', 'RightCollarAttachment', 'WaistBackAttachment',
        'WaistCenterAttachment', 'WaistFrontAttachment',
    ),
    'Left Arm': ('LeftGripAttachment', 'LeftShoulderAttachment'),
    'Right Arm': ('RightGripAttachment', 'RightShoulderAttachment'),
    'Left Leg': ('LeftFootAttachment',),
    'Right Leg': ('RightFootAttachment',),
}
R6_SCALAR_BODY_TYPES = {2: 'GraphicTShirt', 11: 'Shirt', 12: 'Pants', 17: 'Head', 18: 'Face',
                        27: 'Torso', 28: 'RightArm', 29: 'LeftArm', 30: 'LeftLeg', 31: 'RightLeg'}
R6_RIGID_ACCESSORIES = {
    8: 'Hat', 41: 'Hair', 42: 'Face', 43: 'Neck', 44: 'Shoulder',
    45: 'Front', 46: 'Back', 47: 'Waist', 57: 'Ear', 58: 'Eye',
    76: 'Eyebrow', 77: 'Eyelash',
}
R15_ONLY_LAYERED_TYPES = set(range(64, 73))
R15_ANIMATION_TYPES = {48, 50, 51, 52, 53, 54, 55, 78}
R15_ONLY_SCALES = {'bodyType', 'proportion'}


def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'


def _inspect_cached_model(asset_id, kind, model_root):
    """Return cached RBXM facts for R6 compatibility without network I/O."""
    if model_root is None:
        return {'cached': False}
    path = Path(model_root) / f'{asset_id}.rbxm'
    if not path.is_file():
        return {'cached': False}
    try:
        rows = read_model(path)
    except (ValueError, OSError) as error:
        return {'cached': True, 'error': str(error)}

    if kind in R6_RIGID_ACCESSORIES or kind in R15_ONLY_LAYERED_TYPES:
        handles = {r['id'] for r in rows if r['class'] in ('Part', 'MeshPart') and r['properties'].get('Name') == 'Handle'}
        has_wrap_layer = any(r['class'] == 'WrapLayer' and r.get('parent') in handles for r in rows)
        return {'cached': True, 'has_wrap_layer': has_wrap_layer}

    if kind in (27, 28, 29, 30, 31):
        try:
            manifest = describe(path, kind, 'R6')
            return {'cached': True, 'r6_manifest': manifest}
        except ValueError as error:
            return {'cached': True, 'r6_error': str(error)}

    if kind == 17:
        meshes = [r for r in rows if r['class'] == 'SpecialMesh']
        if meshes:
            props = meshes[0]['properties']
            return {
                'cached': True,
                'head_mesh': {
                    'MeshType': props.get('MeshType', 0),
                    'MeshId': props.get('MeshId', props.get('MeshContent', '')),
                    'Scale': props.get('Scale', [1.25, 1.25, 1.25]),
                },
            }
    return {'cached': True}


def validate_r6_rig_structure(parts, joints):
    """Validate that the generated R6 rig contains all 6 body parts, root, and 6 Motor6Ds."""
    errors = []
    part_names = {p['name'] for p in parts}
    for required in R6_ALL_PARTS:
        if required not in part_names:
            errors.append(f'Missing R6 part: {required}')
    joint_map = {j['name']: (j['part0'], j['part1']) for j in joints}
    for jname, p0, p1 in R6_JOINTS:
        if joint_map.get(jname) != (p0, p1):
            errors.append(f'Missing or misbound R6 Motor6D: {jname}')
    return len(errors) == 0, errors


def build_r6_character(model, model_root=None):
    """Convert any canonical avatar model into a valid R6 character build plan.

    Preserves the caller's original selection data untouched, resolves R6
    CharacterMesh/clothing/face/accessory entries, and filters R15-only assets.
    """
    source_snapshot = copy.deepcopy(model)
    canonical = avatar_model.canonical(source_snapshot)
    validate_selection(canonical)
    source_fingerprint = avatar_model.fingerprint(canonical)

    kept_assets = []
    applied_assets = []
    incompatible_assets = []
    character_meshes = []
    clothing = {'shirt': None, 'pants': None, 'tshirt': None}
    face_id = None
    head_info = None
    layering_map = {}
    notes = []

    for asset in canonical.get('assets', []):
        kind = asset_type(asset)
        aid = asset.get('id')
        name = asset.get('name') or f'Asset {aid}'
        cached = _inspect_cached_model(aid, kind, model_root)

        if kind == 79:
            incompatible_assets.append({
                'asset_id': aid, 'asset_type': kind, 'name': name,
                'reason': 'DynamicHead (79) requires R15; classic R6 Head retained',
            })
            continue

        if kind in R15_ONLY_LAYERED_TYPES or (kind in R6_RIGID_ACCESSORIES and cached.get('has_wrap_layer')):
            incompatible_assets.append({
                'asset_id': aid, 'asset_type': kind, 'name': name,
                'reason': 'Layered clothing / WrapLayer requires an R15 rig',
            })
            continue

        if kind in R15_ANIMATION_TYPES:
            incompatible_assets.append({
                'asset_id': aid, 'asset_type': kind, 'name': name,
                'reason': 'R15 animation asset omitted for R6 character rig',
            })
            continue

        if kind in (27, 28, 29, 30, 31):
            if 'r6_error' in cached:
                incompatible_assets.append({
                    'asset_id': aid, 'asset_type': kind, 'name': name,
                    'reason': f'R15-only body asset lacks R6 CharacterMesh ({cached["r6_error"]})',
                })
                continue
            if 'r6_manifest' in cached:
                cm = copy.deepcopy(cached['r6_manifest']['character_mesh'])
                cm['asset_id'] = aid
                cm['slot'] = BODY_TYPES[kind]
                character_meshes.append(cm)
            else:
                notes.append({
                    'asset_id': aid, 'asset_type': kind,
                    'note': 'Body part forwarded to engine R6 HumanoidDescription without cached RBXM',
                })
            kept_assets.append(copy.deepcopy(asset))
            applied_assets.append({'asset_id': aid, 'asset_type': kind, 'name': name, 'role': f'R6Body:{BODY_TYPES[kind]}'})
            continue

        if kind in R6_SCALAR_BODY_TYPES:
            if kind == 11:
                clothing['shirt'] = aid
            elif kind == 12:
                clothing['pants'] = aid
            elif kind == 2:
                clothing['tshirt'] = aid
            elif kind == 18:
                face_id = aid
            elif kind == 17:
                head_info = {'asset_id': aid, **(cached.get('head_mesh') or {})}
            kept_assets.append(copy.deepcopy(asset))
            applied_assets.append({'asset_id': aid, 'asset_type': kind, 'name': name, 'role': R6_SCALAR_BODY_TYPES[kind]})
            continue

        if kind in R6_RIGID_ACCESSORIES:
            cleaned = copy.deepcopy(asset)
            meta = cleaned.get('meta')
            if isinstance(meta, dict) and ('order' in meta or 'puffiness' in meta):
                cleaned['meta'] = {k: v for k, v in meta.items() if k not in ('order', 'puffiness')}
                notes.append({'asset_id': aid, 'note': 'Removed R15 layering metadata for R6 rigid accessory'})
            if cached.get('cached'):
                layering_map[aid] = False
            kept_assets.append(cleaned)
            applied_assets.append({'asset_id': aid, 'asset_type': kind, 'name': name, 'role': f'Accessory:{R6_RIGID_ACCESSORIES[kind]}'})
            continue

        incompatible_assets.append({
            'asset_id': aid, 'asset_type': kind, 'name': name,
            'reason': 'Unsupported asset category for R6 character builder',
        })

    adapted_scales = {}
    omitted_scales = {}
    for key, value in (canonical.get('scales') or {}).items():
        if key in R15_ONLY_SCALES:
            omitted_scales[key] = value
        else:
            adapted_scales[key] = value

    colors = avatar_model.rgb_colors(canonical)
    r6_model = {
        'playerAvatarType': 'R6',
        'assets': kept_assets,
        'scales': adapted_scales,
        **({'bodyColors': colors} if colors else {}),
    }

    from studio_avatar_fixture import description
    desc = description(r6_model, layering_map)

    parts = [
        {
            'name': pname,
            'class': 'Part',
            'size': list(R6_PART_SIZES[pname]),
            'attachments': list(R6_ATTACHMENTS[pname]),
        }
        for pname in R6_ALL_PARTS
    ]
    joints = [{'name': jname, 'class': 'Motor6D', 'part0': p0, 'part1': p1} for jname, p0, p1 in R6_JOINTS]
    valid_rig, rig_errors = validate_r6_rig_structure(parts, joints)

    return {
        'rig_type': 'R6',
        'valid_r6_rig': valid_rig,
        'rig_errors': rig_errors,
        'source_fingerprint': source_fingerprint,
        'adapted_model': r6_model,
        'description': desc,
        'parts': parts,
        'joints': joints,
        'character_meshes': character_meshes,
        'clothing': clothing,
        'face': face_id,
        'head': head_info,
        'accessories': copy.deepcopy(desc['accessories']),
        'body_colors': colors,
        'applied_assets': applied_assets,
        'incompatible_assets': incompatible_assets,
        'omitted_scales': omitted_scales,
        'notes': notes,
        'r6_enum': dict(R6_ENUM),
        'ready_for_controlled_experience': valid_rig and len(desc['unsupported']) == 0,
    }


def export_r6_controlled_experience(model, output_path, model_root=None, allow_controlled_experience=False):
    """Export a playable R6 Studio/controlled-experience place (.rbxlx).

    Applies the R6-converted HumanoidDescription to joining players via
    Players:CreateHumanoidModelFromDescriptionAsync(..., Enum.HumanoidRigType.R6)
    and verifies the 6-part R6 rig in Studio Run (F8) or Play (F5).
    """
    from studio_avatar_fixture import _item

    r6_build = build_r6_character(model, model_root=model_root)
    if not r6_build['valid_r6_rig']:
        raise ValueError('Generated R6 rig structure is invalid: ' + ', '.join(r6_build['rig_errors']))

    root = ET.Element('roblox', {'version': '4'})
    for value in ('null', 'nil'):
        ET.SubElement(root, 'External').text = value

    workspace, _ = _item(root, 'Workspace', 'WORKSPACE', 'Workspace')
    ground, gprops = _item(workspace, 'Part', 'GROUND', 'Baseplate')
    ET.SubElement(gprops, 'bool', {'name': 'Anchored'}).text = 'true'
    gsize = ET.SubElement(gprops, 'Vector3', {'name': 'size'})
    for axis, val in zip(('X', 'Y', 'Z'), (256, 1, 256)):
        ET.SubElement(gsize, axis).text = str(val)
    spawn, sprops = _item(workspace, 'SpawnLocation', 'SPAWN', 'SpawnLocation')
    ET.SubElement(sprops, 'bool', {'name': 'Anchored'}).text = 'true'
    ssize = ET.SubElement(sprops, 'Vector3', {'name': 'size'})
    for axis, val in zip(('X', 'Y', 'Z'), (12, 1, 12)):
        ET.SubElement(ssize, axis).text = str(val)
    sframe = ET.SubElement(sprops, 'CoordinateFrame', {'name': 'CFrame'})
    for key, val in [('X', 0), ('Y', 1), ('Z', 0)] + [(f'R{r}{c}', int(r == c)) for r in range(3) for c in range(3)]:
        ET.SubElement(sframe, key).text = str(val)

    storage, _ = _item(root, 'ReplicatedStorage', 'STORAGE', 'ReplicatedStorage')
    spec_node, spec_props = _item(storage, 'StringValue', 'R6SPEC', 'XmodzR6AvatarSpec')
    payload = {
        'formatVersion': 1,
        'rigType': 'R6',
        'allowControlledExperience': bool(allow_controlled_experience),
        'description': r6_build['description'],
        'appliedAssets': r6_build['applied_assets'],
        'incompatibleAssets': r6_build['incompatible_assets'],
        'accountWrites': False,
    }
    ET.SubElement(spec_props, 'string', {'name': 'Value'}).text = json.dumps(payload, separators=(',', ':'))

    server, _ = _item(root, 'ServerScriptService', 'SCRIPTS', 'ServerScriptService')
    srv_script, srv_props = _item(server, 'Script', 'R6LIVE', 'R6LiveAvatar')
    ET.SubElement(srv_props, 'ProtectedString', {'name': 'Source'}).text = (
        ROOT / 'studio/R6LiveAvatar.server.luau'
    ).read_text(encoding='utf8')
    ET.SubElement(srv_props, 'bool', {'name': 'Disabled'}).text = 'false'

    starter, _ = _item(root, 'StarterPlayer', 'STARTER', 'StarterPlayer')
    starter_scripts, _ = _item(starter, 'StarterPlayerScripts', 'STARTERSCRIPTS', 'StarterPlayerScripts')
    cam_script, cam_props = _item(starter_scripts, 'LocalScript', 'R6CAMERA', 'R6CameraSync')
    ET.SubElement(cam_props, 'ProtectedString', {'name': 'Source'}).text = (
        ROOT / 'studio/R6CameraSync.client.luau'
    ).read_text(encoding='utf8')
    ET.SubElement(cam_props, 'bool', {'name': 'Disabled'}).text = 'false'

    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(dest, encoding='utf-8', xml_declaration=True)
    return {'place': str(dest), 'r6_build': r6_build}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', choices=['local', 'observed'], default='local')
    parser.add_argument('--avatar', type=Path, help='Optional explicit avatar model JSON file')
    parser.add_argument('--export-place', type=Path, default=Path('diagnostics/studio-body-tests/R6LiveExperience.rbxlx'))
    parser.add_argument('--allow-controlled-experience', action='store_true')
    parser.add_argument('--json', action='store_true', help='Print full build summary JSON')
    args = parser.parse_args()

    data_root = _data_root()
    if args.avatar is not None:
        selected_model = json.loads(args.avatar.read_text(encoding='utf8'))
    else:
        state = json.loads((data_root / 'local-inventory.json').read_text(encoding='utf8'))
        uid = str(state['activeUserId'])
        selected_model = (
            state.get('avatarBaselines', {}).get(uid, {}).get('avatarModel')
            if args.source == 'observed'
            else state.get('localAvatars', {}).get(uid)
        )
        if not selected_model:
            raise SystemExit('No selected outfit found for active account')

    exported = export_r6_controlled_experience(
        selected_model,
        args.export_place,
        model_root=data_root / 'avatar-models',
        allow_controlled_experience=args.allow_controlled_experience,
    )
    build = exported['r6_build']
    summary = {
        'place': exported['place'],
        'rig_type': build['rig_type'],
        'valid_r6_rig': build['valid_r6_rig'],
        'applied_assets': build['applied_assets'],
        'incompatible_assets': build['incompatible_assets'],
        'character_meshes': len(build['character_meshes']),
        'ready_for_controlled_experience': build['ready_for_controlled_experience'],
        'account_writes': False,
        'third_party_packet_injection': False,
    }
    print(json.dumps(build if args.json else summary, indent=2))
