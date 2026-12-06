"""Construct 0.749 (ea_lz4) live R15 body, head, joint, attachment, and cage updates."""
import math
import re
import struct

import numpy as np

from avatar_model import rgb_colors
from body_assets import BODY_TYPES, PRIMARY_ANCHOR, R15_PARTS, asset_type, describe, live_rig

PART_SLOT = {
    'Head': 'headColor',
    'UpperTorso': 'torsoColor',
    'LowerTorso': 'torsoColor',
    'LeftUpperArm': 'leftArmColor',
    'LeftLowerArm': 'leftArmColor',
    'LeftHand': 'leftArmColor',
    'RightUpperArm': 'rightArmColor',
    'RightLowerArm': 'rightArmColor',
    'RightHand': 'rightArmColor',
    'LeftUpperLeg': 'leftLegColor',
    'LeftLowerLeg': 'leftLegColor',
    'LeftFoot': 'leftLegColor',
    'RightUpperLeg': 'rightLegColor',
    'RightLowerLeg': 'rightLegColor',
    'RightFoot': 'rightLegColor',
}

R15_JOINTS = (
    ('Root', 'LowerTorso', 'HumanoidRootPart', 'LowerTorso', 'RootRigAttachment'),
    ('Waist', 'UpperTorso', 'LowerTorso', 'UpperTorso', 'WaistRigAttachment'),
    ('Neck', 'Head', 'UpperTorso', 'Head', 'NeckRigAttachment'),
    ('LeftShoulder', 'LeftUpperArm', 'UpperTorso', 'LeftUpperArm', 'LeftShoulderRigAttachment'),
    ('LeftElbow', 'LeftLowerArm', 'LeftUpperArm', 'LeftLowerArm', 'LeftElbowRigAttachment'),
    ('LeftWrist', 'LeftHand', 'LeftLowerArm', 'LeftHand', 'LeftWristRigAttachment'),
    ('RightShoulder', 'RightUpperArm', 'UpperTorso', 'RightUpperArm', 'RightShoulderRigAttachment'),
    ('RightElbow', 'RightLowerArm', 'RightUpperArm', 'RightLowerArm', 'RightElbowRigAttachment'),
    ('RightWrist', 'RightHand', 'RightLowerArm', 'RightHand', 'RightWristRigAttachment'),
    ('LeftHip', 'LeftUpperLeg', 'LowerTorso', 'LeftUpperLeg', 'LeftHipRigAttachment'),
    ('LeftKnee', 'LeftLowerLeg', 'LeftUpperLeg', 'LeftLowerLeg', 'LeftKneeRigAttachment'),
    ('LeftAnkle', 'LeftFoot', 'LeftLowerLeg', 'LeftFoot', 'LeftAnkleRigAttachment'),
    ('RightHip', 'RightUpperLeg', 'LowerTorso', 'RightUpperLeg', 'RightHipRigAttachment'),
    ('RightKnee', 'RightLowerLeg', 'RightUpperLeg', 'RightLowerLeg', 'RightKneeRigAttachment'),
    ('RightAnkle', 'RightFoot', 'RightLowerLeg', 'RightFoot', 'RightAnkleRigAttachment'),
)

IDENTITY_ROT = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
IDENTITY_CF = {'position': [0.0, 0.0, 0.0], 'rotation': list(IDENTITY_ROT)}
_DOUBLE_ASSET_SLASH = re.compile(r'^(https?://www\.roblox\.(?:com|qq\.com|s\.robloxdev\.cn))//asset/')


def ref_int(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).strip()
    if ':' in text:
        text = text.split(':', 1)[1]
    return int(text, 16) if text.startswith(('0x', '0X')) else int(text)


def _strip_name(record):
    return (record.get('name') or '').strip("'\"")


def _prop_map(record):
    return {p['name']: p for p in record.get('properties', ())}


def _parse_vector3(value, default=(0.0, 0.0, 0.0)):
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return [float(x) for x in value]
    text = str(value or '').strip()
    if text.startswith('(') and text.endswith(')'):
        parts = [p.strip() for p in text[1:-1].split(',')]
        if len(parts) == 3:
            return [float(p) for p in parts]
    return list(default)


def _parse_cframe(prop_dict, name='CFrame', default=None):
    entry = prop_dict.get(name)
    if not entry:
        return dict(default or IDENTITY_CF)
    val = entry.get('value')
    if isinstance(val, dict) and 'position' in val and 'rotation' in val:
        return {'position': [float(x) for x in val['position']], 'rotation': [float(x) for x in val['rotation']]}
    text = str(val or '')
    pos_match = re.search(r'Position=\(([^)]+)\)', text)
    rot_match = re.search(r'Rot=\[([^\]]+)\]', text)
    if pos_match:
        pos = [float(x.strip()) for x in pos_match.group(1).split(',')]
        rot = [float(x.strip()) for x in rot_match.group(1).split(',')] if rot_match else list(IDENTITY_ROT)
        if len(pos) == 3 and len(rot) == 9:
            return {'position': pos, 'rotation': rot}
    return dict(default or IDENTITY_CF)


def _scale_cframe(cf, factors):
    fx, fy, fz = factors
    pos = cf.get('position', [0.0, 0.0, 0.0])
    return {
        'position': [float(pos[0]) * fx, float(pos[1]) * fy, float(pos[2]) * fz],
        'rotation': [float(v) for v in cf.get('rotation', IDENTITY_ROT)],
    }


def _normalize_content(uri):
    text = str(uri or '').strip()
    if not text:
        return ''
    return _DOUBLE_ASSET_SLASH.sub(r'\1/asset/', text)


def surface_appearance_properties(schema, raw_props):
    """Map RBXM SurfaceAppearance properties to 0.749 replication schema fields."""
    sa_cls = next((c for c in schema.instances if c.name == 'SurfaceAppearance'), None)
    if sa_cls is None:
        return None
    sa_schema = {p.name for p in sa_cls.properties}
    mapped = {name: raw_props[name] for name in ('Name', 'Color', 'AlphaMode') if name in raw_props and name in sa_schema}
    for name in ('ColorMap', 'NormalMap', 'MetalnessMap', 'RoughnessMap', 'EmissiveMask'):
        target_name = name + 'Content'
        if target_name not in sa_schema:
            continue
        value = _normalize_content(raw_props.get(name) or raw_props.get(target_name) or '')
        if value:
            mapped[target_name] = value
    if 'numExpectedDirectChildren' in sa_schema:
        mapped.setdefault('numExpectedDirectChildren', 0)
    return mapped


def _cf_matrix(cf):
    m = np.eye(4, dtype=float)
    m[:3, :3] = np.asarray(cf['rotation'], dtype=float).reshape(3, 3)
    m[:3, 3] = np.asarray(cf['position'], dtype=float)
    return m


def _scales_for_rig(avatar):
    raw = avatar.get('scales') or {}
    parsed = {}
    for key, default in (('height', 1.0), ('width', 1.0), ('depth', 1.0), ('head', 1.0), ('proportion', 0.0), ('bodyType', 0.0)):
        value = float(raw.get(key, default))
        positive = key in ('height', 'width', 'depth', 'head')
        if not math.isfinite(value) or (positive and value <= 0.0) or (not positive and value < 0.0):
            raise ValueError(f'Invalid avatar scale {key}')
        parsed[key] = value
    return parsed


def _part_scale_factors(part_name, scales):
    if part_name == 'Head':
        s = scales['head']
        return (s, s, s)
    return (scales['width'], scales['height'], scales['depth'])


def _body_color_rgb(part_name, body_colors, fallback_rgb):
    slot = PART_SLOT.get(part_name)
    hex_val = (body_colors or {}).get(slot, '') if slot else ''
    if isinstance(hex_val, str):
        cleaned = hex_val.lstrip('#').strip()
        if len(cleaned) == 6:
            try:
                return [int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)]
            except ValueError:
                pass
    return list(fallback_rgb)


def _compute_hip_height(effective_atts, part_sizes, motor_fallback):
    def _joint_cf(motor_name, p0, p1, att_name):
        c0 = effective_atts.get(p0, {}).get(att_name)
        c1 = effective_atts.get(p1, {}).get(att_name)
        if c0 is not None and c1 is not None:
            return c0, c1
        return motor_fallback[motor_name]

    root_c0, root_c1 = _joint_cf('Root', 'HumanoidRootPart', 'LowerTorso', 'RootRigAttachment')
    hrp_size = part_sizes.get('HumanoidRootPart', [2.0, 2.0, 1.0])
    lower_torso_from_hrp = _cf_matrix(root_c0) @ np.linalg.inv(_cf_matrix(root_c1))

    side_heights = []
    for side in ('Left', 'Right'):
        hip_c0, hip_c1 = _joint_cf(f'{side}Hip', 'LowerTorso', f'{side}UpperLeg', f'{side}HipRigAttachment')
        knee_c0, knee_c1 = _joint_cf(f'{side}Knee', f'{side}UpperLeg', f'{side}LowerLeg', f'{side}KneeRigAttachment')
        ankle_c0, ankle_c1 = _joint_cf(f'{side}Ankle', f'{side}LowerLeg', f'{side}Foot', f'{side}AnkleRigAttachment')
        foot_cf = (
            lower_torso_from_hrp
            @ _cf_matrix(hip_c0) @ np.linalg.inv(_cf_matrix(hip_c1))
            @ _cf_matrix(knee_c0) @ np.linalg.inv(_cf_matrix(knee_c1))
            @ _cf_matrix(ankle_c0) @ np.linalg.inv(_cf_matrix(ankle_c1))
        )
        foot_size = part_sizes.get(f'{side}Foot', [1.0, 0.25, 1.0])
        foot_bottom_y = (foot_cf @ np.array([0.0, -foot_size[1] / 2.0, 0.0, 1.0]))[1]
        side_heights.append((-hrp_size[1] / 2.0) - foot_bottom_y)
    return float(max(side_heights))


def _part_visual_records(make_instance, schema, part_entry, asset_id, model_id, server_part, factors, body_colors, alloc):
    name = part_entry['name']
    props = part_entry['properties']
    server_props = _prop_map(server_part)
    server_cf = _parse_cframe(server_props, 'CFrame')
    server_part_id = ref_int(server_part['reference'])
    scaled_size = [float(a) * b for a, b in zip(props['size'], factors)]
    fallback_rgb = props.get('Color3uint8', [163, 162, 165])
    rgb = _body_color_rgb(name, body_colors, fallback_rgb)
    records = []

    if part_entry.get('part_class') == 'SpecialMeshPart':
        sm = part_entry['special_mesh']
        visual_id = alloc()
        mesh_id = alloc()
        weld_id = alloc()
        records.append(make_instance(schema, 'Part', visual_id, model_id, {
            'Name': name,
            'size': scaled_size,
            'Color3uint8': rgb,
            'Transparency': float(props.get('Transparency', 0.0)),
            'CanCollide': False,
            'CanTouch': False,
            'CanQuery': False,
            'Massless': True,
            'Anchored': False,
            'Locked': True,
            'CastShadow': True,
            'CFrame': server_cf,
            'SourceAssetId': int(asset_id),
            'numExpectedDirectChildren': 2,
        }, new_tag=0xe1, protocol='ea_lz4'))
        records.append(make_instance(schema, 'SpecialMesh', mesh_id, visual_id, {
            'Name': str(sm.get('Name', 'Mesh')),
            'MeshType': int(sm.get('MeshType', 5)),
            'MeshContent': _normalize_content(sm.get('MeshContent', '')),
            'TextureContent': _normalize_content(sm.get('TextureContent', '')),
            'Scale': [float(a) * b for a, b in zip(sm.get('Scale', [1.0, 1.0, 1.0]), factors)],
            'Offset': [float(a) * b for a, b in zip(sm.get('Offset', [0.0, 0.0, 0.0]), factors)],
            'VertexColor': [float(v) for v in sm.get('VertexColor', [1.0, 1.0, 1.0])],
            'numExpectedDirectChildren': 0,
        }, new_tag=0xe1, protocol='ea_lz4'))
        records.append(make_instance(schema, 'Weld', weld_id, visual_id, {
            'Name': 'XmodzBodyWeld',
            'Part0': server_part_id,
            'Part1': visual_id,
            'C0': IDENTITY_CF,
            'C1': IDENTITY_CF,
            'Enabled': True,
            'numExpectedDirectChildren': 0,
        }, new_tag=0xe1, protocol='ea_lz4'))
        return records, {'part_name': name, 'asset_id': int(asset_id), 'instance_id': visual_id,
                         'server_part': name, 'size': scaled_size, 'kind': 'SpecialMesh'}

    part_model_id = part_entry.get('model_instance_id')
    has_face_controls = any(child['class'] == 'FaceControls' for child in part_entry.get('visual_descendants', ()))
    surfaces = [
        child for child in part_entry.get('visual_descendants', ())
        if child['class'] == 'SurfaceAppearance'
        and (part_model_id is None or child.get('parent') is None or child.get('parent') == part_model_id)
    ]
    mapped_surfaces = [
        mapped for child in surfaces
        for mapped in (surface_appearance_properties(schema, child.get('properties', {})),)
        if mapped is not None
    ]
    visual_id = alloc()
    weld_id = alloc()
    child_count = 1 + (1 if has_face_controls else 0) + len(mapped_surfaces)
    mesh_props = {
        'Name': name,
        'size': scaled_size,
        'InitialSize': [float(v) for v in props['InitialSize']],
        'JointOffset': [float(a) * b for a, b in zip(props.get('JointOffset', [0.0, 0.0, 0.0]), factors)],
        'HasJointOffset': bool(props.get('HasJointOffset', False)),
        'HasSkinnedMesh': bool(props.get('HasSkinnedMesh', False)),
        'MeshContent': _normalize_content(props['MeshContent']),
        'TextureContent': _normalize_content(props.get('TextureContent', '')),
        'Color3uint8': rgb,
        'Transparency': float(props.get('Transparency', 0.0)),
        'DoubleSided': bool(props.get('DoubleSided', False)),
        'RenderFidelityReplicate': 1,
        'CanCollide': False,
        'CanTouch': False,
        'CanQuery': False,
        'Massless': True,
        'Anchored': False,
        'Locked': True,
        'CastShadow': True,
        'CFrame': server_cf,
        'SourceAssetId': int(asset_id),
        'numExpectedDirectChildren': child_count,
    }
    records.append(make_instance(schema, 'MeshPart', visual_id, model_id, mesh_props, new_tag=0xe1, protocol='ea_lz4'))
    if has_face_controls:
        records.append(make_instance(schema, 'FaceControls', alloc(), visual_id, {
            'Name': 'FaceControls',
            'numExpectedDirectChildren': 0,
        }, new_tag=0xe1, protocol='ea_lz4'))
    for mapped in mapped_surfaces:
        records.append(make_instance(schema, 'SurfaceAppearance', alloc(), visual_id, mapped, new_tag=0xe1, protocol='ea_lz4'))
    records.append(make_instance(schema, 'Weld', weld_id, visual_id, {
        'Name': 'XmodzBodyWeld',
        'Part0': server_part_id,
        'Part1': visual_id,
        'C0': IDENTITY_CF,
        'C1': IDENTITY_CF,
        'Enabled': True,
        'numExpectedDirectChildren': 0,
    }, new_tag=0xe1, protocol='ea_lz4'))
    return records, {'part_name': name, 'asset_id': int(asset_id), 'instance_id': visual_id,
                     'server_part': name, 'size': scaled_size, 'kind': 'MeshPart'}


def _wrap_target_updates(make_prop_update, schema, server_wt, part_entry, factors):
    # Do not emit WrapTarget property updates (CageMeshContent uses wire type 61
    # in 0xe7 property updates, which is unverified and caused Error 260 crashes
    # in live 0.749 sessions).
    return []


def construct_0749_r15_body(schema, own, root_ref, avatar, model_root, next_id, make_instance, make_prop_update):
    """Build 0.749 (ea_lz4) visual limbs/head + server rig alignment + cage updates."""
    if avatar.get('playerAvatarType', 'R15') != 'R15':
        raise ValueError('0.749 live body replacement requires R15 playerAvatarType')
    if live_rig(own, root_ref) != 'R15':
        raise ValueError('0.749 live body replacement requires a live R15 server character')

    scales = _scales_for_rig(avatar)
    body_colors = rgb_colors(avatar)

    selected = []
    seen_slots = set()
    for asset in avatar.get('assets', ()):
        kind = asset_type(asset)
        if kind not in BODY_TYPES:
            continue
        if kind in seen_slots:
            raise ValueError(f'Duplicate selected body asset type {kind}')
        seen_slots.add(kind)
        model_path = model_root / f"{int(asset['id'])}.rbxm"
        if not model_path.exists():
            raise FileNotFoundError(f"Missing body model file {model_path.name}")
        manifest = describe(model_path, kind, 'R15')
        selected.append((asset, manifest))

    if not selected:
        return [], [], {}, next_id

    by_parent = {}
    for row in own:
        by_parent.setdefault(row.get('parent'), []).append(row)

    server_parts = {}
    server_humanoid = None
    for row in by_parent.get(root_ref, ()):
        name = _strip_name(row)
        if row['class'] in ('Part', 'MeshPart') and name:
            server_parts[name] = row
        elif row['class'] == 'Humanoid' and server_humanoid is None:
            server_humanoid = row

    server_atts = {}
    server_att_cf = {}
    server_part_sizes = {}
    server_motors = {}
    server_wraps = {}
    motor_fallback = {}
    for part_name, part_row in server_parts.items():
        pmap = _prop_map(part_row)
        server_part_sizes[part_name] = _parse_vector3((pmap.get('size') or {}).get('value'), (1.0, 1.0, 1.0))
        part_atts = {}
        part_att_rows = {}
        for child in by_parent.get(part_row['reference'], ()):
            cname = _strip_name(child)
            if child['class'] == 'Attachment' and cname:
                part_att_rows[cname] = child
                part_atts[cname] = _parse_cframe(_prop_map(child), 'CFrame')
            elif child['class'] == 'Motor6D' and cname:
                server_motors[cname] = child
                cmap = _prop_map(child)
                motor_fallback[cname] = (_parse_cframe(cmap, 'C0'), _parse_cframe(cmap, 'C1'))
            elif child['class'] == 'WrapTarget' and part_name not in server_wraps:
                server_wraps[part_name] = child
        server_atts[part_name] = part_att_rows
        server_att_cf[part_name] = part_atts

    cur_id = int(next_id)

    def alloc():
        nonlocal cur_id
        value = cur_id
        cur_id += 1
        return value

    model_id = alloc()
    root_int = ref_int(root_ref)
    part_entries = []
    effective_atts = {k: dict(v) for k, v in server_att_cf.items()}
    effective_sizes = dict(server_part_sizes)

    for asset, manifest in selected:
        for entry in manifest['parts']:
            pname = entry['name']
            if pname not in server_parts:
                raise ValueError(f'Missing server R15 limb {pname}')
            factors = _part_scale_factors(pname, scales)
            scaled_atts = {aname: _scale_cframe(acf, factors) for aname, acf in entry['attachments'].items()}
            effective_atts.setdefault(pname, {}).update(scaled_atts)
            effective_sizes[pname] = [float(a) * b for a, b in zip(entry['properties']['size'], factors)]
            part_entries.append((asset, entry, factors, scaled_atts))

    visual_part_records = []
    replaced_parts = []
    for asset, entry, factors, _scaled_atts in part_entries:
        recs, meta = _part_visual_records(
            make_instance, schema, entry, asset['id'], model_id, server_parts[entry['name']],
            factors, body_colors, alloc,
        )
        visual_part_records.extend(recs)
        replaced_parts.append(meta)

    records = [make_instance(schema, 'Model', model_id, root_int, {
        'Name': 'XmodzLocalBodyPreview',
        'Archivable': True,
        'numExpectedDirectChildren': len(part_entries),
    }, new_tag=0xe1, protocol='ea_lz4')]
    records.extend(visual_part_records)

    replaced_names = {entry['name'] for _a, entry, _f, _s in part_entries}
    for motor_name, _host, p0_name, p1_name, rig_att in R15_JOINTS:
        if p0_name not in replaced_names and p1_name not in replaced_names:
            continue
        motor = server_motors.get(motor_name)
        if motor is None:
            continue
        c0 = effective_atts.get(p0_name, {}).get(rig_att)
        c1 = effective_atts.get(p1_name, {}).get(rig_att)
        if c0 is None or c1 is None:
            continue
        motor_id = ref_int(motor['reference'])
        records.append(make_prop_update(schema, motor_id, 'Motor6D', 'C0', c0, prop_tag=0xe7))
        records.append(make_prop_update(schema, motor_id, 'Motor6D', 'C1', c1, prop_tag=0xe7))

    for _asset, entry, factors, scaled_atts in part_entries:
        pname = entry['name']
        s_atts = server_atts.get(pname, {})
        for aname, acf in scaled_atts.items():
            att_row = s_atts.get(aname)
            if att_row is not None:
                records.append(make_prop_update(schema, ref_int(att_row['reference']), 'Attachment', 'CFrame', acf, prop_tag=0xe7))
        records.extend(_wrap_target_updates(make_prop_update, schema, server_wraps.get(pname), entry, factors))

    if server_humanoid is not None and any(k in replaced_names for k in (
        'LowerTorso', 'LeftUpperLeg', 'LeftLowerLeg', 'LeftFoot', 'RightUpperLeg', 'RightLowerLeg', 'RightFoot'
    )):
        hip_height = _compute_hip_height(effective_atts, effective_sizes, motor_fallback)
        if math.isfinite(hip_height) and hip_height >= 0.0:
            records.append(make_prop_update(schema, ref_int(server_humanoid['reference']), 'Humanoid', 'HipHeight', hip_height, prop_tag=0xe7))

    for _asset, entry, _factors, _scaled_atts in part_entries:
        s_part = server_parts[entry['name']]
        s_id = ref_int(s_part['reference'])
        records.append(make_prop_update(schema, s_id, s_part['class'], 'Transparency', 1.0, prop_tag=0xe7))
        records.append(make_prop_update(schema, s_id, s_part['class'], 'CastShadow', False, prop_tag=0xe7))

    return records, replaced_parts, effective_atts, cur_id


def construct_0749_r6_body(
    schema,
    own,
    root_ref,
    avatar,
    model_root,
    next_id,
    make_instance,
    make_delete_instance=None,
    replace_server=True,
    make_prop_update=None,
):
    """Build 0.749 (ea_lz4) CharacterMesh and Head replacements for a live R6 server character."""
    if avatar.get('playerAvatarType', 'R6') != 'R6':
        raise ValueError('0.749 live R6 body replacement requires R6 playerAvatarType')
    if live_rig(own, root_ref) != 'R6':
        raise ValueError('0.749 live R6 body replacement requires a live R6 server character')

    scales = _scales_for_rig(avatar)
    body_colors = rgb_colors(avatar)

    selected_limbs = []
    selected_head = None
    seen_slots = set()
    for asset in avatar.get('assets', ()):
        kind = asset_type(asset)
        if kind not in BODY_TYPES:
            continue
        if kind in seen_slots:
            raise ValueError(f'Duplicate selected body asset type {kind}')
        seen_slots.add(kind)
        model_path = model_root / f"{int(asset['id'])}.rbxm"
        if not model_path.exists():
            raise FileNotFoundError(f'Missing body model file {model_path.name}')
        if kind in (17, 79):
            try:
                head_manifest = describe(model_path, kind, 'R15')
            except ValueError as err:
                raise ValueError('0.749 live R6 head replacement requires a standalone R6 head implementation') from err
            if len(head_manifest.get('parts', ())) != 1 or head_manifest['parts'][0]['name'] != 'Head':
                raise ValueError('0.749 live R6 head replacement requires a standalone R6 head implementation')
            selected_head = (asset, head_manifest['parts'][0])
            continue
        manifest = describe(model_path, kind, 'R6', allow_empty_r6=True)
        selected_limbs.append((asset, kind, manifest))

    existing_meshes = []
    server_head = None
    server_head_atts = {}
    for row in own:
        if row.get('parent') == root_ref:
            if row.get('class') == 'CharacterMesh':
                raw_part = _prop_map(row).get('BodyPart', {}).get('value', '0')
                part_text = str(raw_part).rsplit('=', 1)[-1]
                existing_meshes.append((row, int(part_text) if part_text.isdigit() else None))
            elif row.get('class') in ('Part', 'MeshPart') and _strip_name(row) == 'Head':
                server_head = row
    if server_head is not None:
        for row in own:
            if row.get('parent') == server_head['reference'] and row.get('class') == 'Attachment':
                cname = _strip_name(row)
                if cname:
                    server_head_atts[cname] = row

    records = []
    target_parts = {
        manifest['character_mesh']['BodyPart']
        for _, _, manifest in selected_limbs
        if manifest.get('character_mesh') is not None
    }
    if make_delete_instance is not None:
        for row, body_part in existing_meshes:
            if replace_server or body_part in target_parts:
                records.append(make_delete_instance(ref_int(row['reference'])))

    root_int = ref_int(root_ref)
    cur_id = int(next_id)

    def alloc():
        nonlocal cur_id
        value = cur_id
        cur_id += 1
        return value

    replaced_parts = []
    for asset, kind, manifest in selected_limbs:
        cm = manifest.get('character_mesh')
        if cm is None:
            replaced_parts.append({
                'part_name': manifest['slot'],
                'asset_id': int(asset['id']),
                'kind': 'BlockyR6Default',
            })
            continue
        props = {
            'Name': 'XmodzBody' + manifest['slot'],
            'BodyPart': int(cm['BodyPart']),
            'MeshContent': _normalize_content(cm['MeshContent']),
            'SourceAssetId': int(asset['id']),
            'Archivable': True,
            'numExpectedDirectChildren': 0,
        }
        base_tex = _normalize_content(cm.get('BaseTextureContent', ''))
        if base_tex:
            props['BaseTextureContent'] = base_tex
        overlay_tex = _normalize_content(cm.get('OverlayTextureContent', ''))
        if overlay_tex:
            props['OverlayTextureContent'] = overlay_tex
        mesh_id = alloc()
        records.append(make_instance(schema, 'CharacterMesh', mesh_id, root_int, props, new_tag=0xe1, protocol='ea_lz4'))
        replaced_parts.append({
            'part_name': manifest['slot'],
            'asset_id': int(asset['id']),
            'instance_id': mesh_id,
            'body_part': int(cm['BodyPart']),
            'kind': 'CharacterMesh',
        })

    effective_atts = {}
    if selected_head is not None:
        if server_head is None or make_prop_update is None:
            raise ValueError('0.749 live R6 head replacement requires server Head and property updater')
        head_asset, head_entry = selected_head
        factors = _part_scale_factors('Head', scales)
        scaled_atts = {aname: _scale_cframe(acf, factors) for aname, acf in head_entry['attachments'].items()}
        effective_atts['Head'] = scaled_atts
        model_id = alloc()
        head_records, head_meta = _part_visual_records(
            make_instance, schema, head_entry, head_asset['id'], model_id, server_head,
            factors, body_colors, alloc,
        )
        records.append(make_instance(schema, 'Model', model_id, root_int, {
            'Name': 'XmodzLocalBodyPreview',
            'Archivable': True,
            'numExpectedDirectChildren': 1,
        }, new_tag=0xe1, protocol='ea_lz4'))
        records.extend(head_records)
        for aname, acf in scaled_atts.items():
            att_row = server_head_atts.get(aname)
            if att_row is not None:
                records.append(make_prop_update(schema, ref_int(att_row['reference']), 'Attachment', 'CFrame', acf, prop_tag=0xe7))
        s_head_id = ref_int(server_head['reference'])
        records.append(make_prop_update(schema, s_head_id, server_head['class'], 'Transparency', 1.0, prop_tag=0xe7))
        records.append(make_prop_update(schema, s_head_id, server_head['class'], 'CastShadow', False, prop_tag=0xe7))
        for row in own:
            if row.get('parent') == server_head['reference'] and row.get('class') == 'Decal':
                if make_delete_instance is not None:
                    records.append(make_delete_instance(ref_int(row['reference'])))
                else:
                    records.append(make_prop_update(schema, ref_int(row['reference']), 'Decal', 'Transparency', 1.0, prop_tag=0xe7))
        replaced_parts.append(head_meta)

    return records, replaced_parts, effective_atts, cur_id


SLIM_BODY_PART_ENUM = {17: 0, 79: 0, 27: 1, 29: 2, 28: 3, 30: 4, 31: 5}
SLIM_BODY_COLOR_SLOT = {
    17: 'headColor',
    79: 'headColor',
    27: 'torsoColor',
    29: 'leftArmColor',
    28: 'rightArmColor',
    30: 'leftLegColor',
    31: 'rightLegColor',
}


def construct_0749_slim_description(
    schema,
    own,
    root_ref,
    avatar,
    next_id,
    make_instance,
    make_prop_update,
    make_delete_instance,
    accessory_types,
    replace_server=True,
):
    """Build 0.749 (ea_lz4) HumanoidDescription/BodyPart/Accessory updates for SlimShell characters."""
    humanoids = {row['reference'] for row in own if row.get('class') == 'Humanoid' and row.get('parent') == root_ref}
    description = next(
        (row for row in own if row.get('class') == 'HumanoidDescription' and row.get('parent') in humanoids),
        None,
    )
    if description is None:
        raise ValueError('Slim character requires HumanoidDescription')

    desc_id = ref_int(description['reference'])
    desc_schema = next((c for c in schema.instances if c.name == 'HumanoidDescription'), None)
    desc_props = {p.name for p in desc_schema.properties} if desc_schema else set()
    bpd_schema = next((c for c in schema.instances if c.name == 'BodyPartDescription'), None)
    bpd_props = {p.name for p in bpd_schema.properties} if bpd_schema else set()
    ad_schema = next((c for c in schema.instances if c.name == 'AccessoryDescription'), None)
    ad_props = {p.name for p in ad_schema.properties} if ad_schema else set()

    existing_children = [
        row for row in own
        if row.get('parent') == description['reference']
        and row.get('class') in ('BodyPartDescription', 'AccessoryDescription')
    ]
    records = []
    if replace_server:
        for row in existing_children:
            records.append(make_delete_instance(ref_int(row['reference'])))

    body_colors = rgb_colors(avatar)
    cur_id = int(next_id)
    replaced_body = []
    added_accessories = []
    seen_slots = set()
    shirt_id = 0
    pants_id = 0
    tshirt_id = 0
    order_counter = 1

    for asset in avatar.get('assets', ()):
        if not isinstance(asset, dict) or 'id' not in asset:
            continue
        aid = int(asset['id'])
        kind = asset_type(asset)
        if kind == 11:
            shirt_id = aid
        elif kind == 12:
            pants_id = aid
        elif kind == 2:
            tshirt_id = aid
        elif kind in SLIM_BODY_PART_ENUM:
            if kind in seen_slots:
                continue
            seen_slots.add(kind)
            inst_id = cur_id
            cur_id += 1
            props = {
                'Name': 'BodyPartDescription',
                'AssetId': aid,
                'BodyPart': SLIM_BODY_PART_ENUM[kind],
                'numExpectedDirectChildren': 0,
            }
            slot = SLIM_BODY_COLOR_SLOT.get(kind)
            hex_val = (body_colors or {}).get(slot, '') if slot else ''
            if isinstance(hex_val, str) and len(hex_val.lstrip('#')) == 6 and 'Color' in bpd_props:
                cleaned = hex_val.lstrip('#')
                props['Color'] = [int(cleaned[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
            props = {k: v for k, v in props.items() if k in bpd_props}
            records.append(make_instance(schema, 'BodyPartDescription', inst_id, desc_id, props, new_tag=0xe1, protocol='ea_lz4'))
            replaced_body.append({
                'part_name': BODY_TYPES.get(kind, str(kind)),
                'asset_id': aid,
                'instance_id': inst_id,
                'kind': 'BodyPartDescription',
            })
        elif kind in accessory_types:
            inst_id = cur_id
            cur_id += 1
            meta = asset.get('meta') if isinstance(asset.get('meta'), dict) else {}
            is_layered = kind in range(64, 73)
            order = int(meta.get('order', order_counter))
            order_counter += 1
            props = {
                'Name': 'AccessoryDescription',
                'AssetId': aid,
                'AccessoryType': accessory_types[kind],
                'IsLayered': is_layered,
                'Order': order,
                'numExpectedDirectChildren': 0,
            }
            if ('puffiness' in meta or is_layered) and 'Puffiness' in ad_props:
                props['Puffiness'] = float(meta.get('puffiness', 1.0))
            props = {k: v for k, v in props.items() if k in ad_props}
            records.append(make_instance(schema, 'AccessoryDescription', inst_id, desc_id, props, new_tag=0xe1, protocol='ea_lz4'))
            added_accessories.append({
                'asset_id': aid,
                'name': asset.get('name'),
                'attachment': 'AccessoryDescription',
                'instance_ids': [inst_id],
                'model_type': 'AccessoryDescription',
                'layered': is_layered,
            })

    cur_desc_props = {p['name']: str(p.get('value', '')) for p in description.get('properties', ())}
    scalar_updates = {
        'Shirt': shirt_id,
        'Pants': pants_id,
        'GraphicTShirt': tshirt_id,
    }
    scale_map = (
        ('height', 'HeightScale'),
        ('width', 'WidthScale'),
        ('depth', 'DepthScale'),
        ('head', 'HeadScale'),
        ('bodyType', 'BodyTypeScale'),
        ('proportion', 'ProportionScale'),
    )
    raw_scales = avatar.get('scales') or {}
    for src_key, prop_name in scale_map:
        if src_key in raw_scales and prop_name in desc_props:
            try:
                val = float(raw_scales[src_key])
            except (TypeError, ValueError):
                continue
            if math.isfinite(val) and val >= 0.0:
                scalar_updates[prop_name] = val

    for prop_name, value in scalar_updates.items():
        if prop_name not in desc_props:
            continue
        if isinstance(value, int) and cur_desc_props.get(prop_name) == str(value):
            continue
        records.append(make_prop_update(schema, desc_id, 'HumanoidDescription', prop_name, value, prop_tag=0xe7))

    return records, replaced_body, added_accessories, cur_id

