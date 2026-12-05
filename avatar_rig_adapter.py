"""Universal avatar rig abstraction and cross-rig conversion for local/Studio workflows."""
from __future__ import annotations

import copy
from pathlib import Path

import avatar_model
from body_assets import BODY_TYPES, asset_type, describe, validate_selection
from read_avatar_model import read_model

TARGET_SPECS = {
    'standard_r15': {
        'label': 'Standard R15 (Motor6D)',
        'engine_rig': 'R15',
        'joint_mode': 'Motor6D',
        'supports_layered': True,
        'supports_r15_scales': True,
        'requires_initial_spawn_only': False,
        'requires_controlled_experience': False,
    },
    'r6': {
        'label': 'R6 Converted',
        'engine_rig': 'R6',
        'joint_mode': 'Motor6D',
        'supports_layered': False,
        'supports_r15_scales': False,
        'requires_initial_spawn_only': False,
        'requires_controlled_experience': True,
    },
    'custom_animation_constraint': {
        'label': 'Custom AnimationConstraint Rig (BotSkins-style)',
        'engine_rig': 'R15',
        'joint_mode': 'AnimationConstraint',
        'supports_layered': True,
        'supports_r15_scales': True,
        'requires_initial_spawn_only': False,
        'requires_controlled_experience': True,
    },
    'slim_lod': {
        'label': 'SLIM Initial-Spawn Description (EnableSLIMAvatars)',
        'engine_rig': 'R15',
        'joint_mode': 'SLIM',
        'supports_layered': True,
        'supports_r15_scales': True,
        'requires_initial_spawn_only': True,
        'requires_controlled_experience': True,
    },
}

RIGID_ACCESSORY_TYPES = {8, 41, 42, 43, 44, 45, 46, 47, 57, 58, 76, 77}
LAYERED_TYPES = set(range(64, 73))
CLASSIC_CLOTHING_TYPES = {2, 11, 12}
R6_INCOMPATIBLE_SCALES = {'bodyType', 'proportion'}


def _cached_layering(assets, model_root):
    layering = {}
    if model_root is None:
        return layering
    root = Path(model_root)
    for asset in assets:
        identifier = asset.get('id')
        kind = asset_type(asset)
        if kind not in RIGID_ACCESSORY_TYPES and kind not in LAYERED_TYPES:
            continue
        path = root / f'{identifier}.rbxm'
        if not path.is_file():
            continue
        try:
            rows = read_model(path)
        except ValueError:
            continue
        handles = {r['id'] for r in rows if r['class'] in ('Part', 'MeshPart') and r['properties'].get('Name') == 'Handle'}
        layering[identifier] = any(r['class'] == 'WrapLayer' and r.get('parent') in handles for r in rows)
    return layering


def adapt_avatar_for_target(model, target, model_root=None):
    """Adapt a canonical local avatar model to a specific rig/execution target.

    Returns a deterministic projection containing the adapted model, an engine
    HumanoidDescription spec, omitted/converted assets, and execution boundaries.
    """
    if target not in TARGET_SPECS:
        raise ValueError(f'Unknown avatar rig target: {target}')
    spec = TARGET_SPECS[target]
    canonical = avatar_model.canonical(model)
    validate_selection(canonical)

    if target == 'r6':
        from r6_avatar_builder import build_r6_character
        r6_build = build_r6_character(canonical, model_root=model_root)
        r6_manifests = {
            cm['asset_id']: {
                'slot': cm['slot'],
                'character_mesh': {
                    'BodyPart': cm['BodyPart'],
                    'MeshContent': cm['MeshContent'],
                    'BaseTextureContent': cm['BaseTextureContent'],
                    'OverlayTextureContent': cm['OverlayTextureContent'],
                },
            }
            for cm in r6_build['character_meshes']
        }
        return {
            'target': target,
            'label': spec['label'],
            'engine_rig': r6_build['rig_type'],
            'joint_mode': spec['joint_mode'],
            'requires_initial_spawn_only': spec['requires_initial_spawn_only'],
            'requires_controlled_experience': spec['requires_controlled_experience'],
            'source_fingerprint': r6_build['source_fingerprint'],
            'adapted_model': r6_build['adapted_model'],
            'description': r6_build['description'],
            'omitted_assets': r6_build['incompatible_assets'],
            'omitted_scales': r6_build['omitted_scales'],
            'r6_manifests': r6_manifests,
            'notes': r6_build['notes'],
            'ready_for_engine_description': r6_build['ready_for_controlled_experience'],
        }

    assets = list(canonical.get('assets', []))
    layering = _cached_layering(assets, model_root)
    kept_assets = []
    omitted_assets = []
    notes = []
    r6_manifests = {}

    for asset in assets:
        kind = asset_type(asset)
        aid = asset.get('id')
        name = asset.get('name') or f'Asset {aid}'
        is_layered = kind in LAYERED_TYPES or layering.get(aid) is True
        if not spec['supports_layered'] and is_layered:
            omitted_assets.append({
                'asset_id': aid, 'asset_type': kind, 'name': name,
                'reason': 'Layered clothing is unsupported on R6 rigs',
            })
            continue

        if target == 'r6' and kind in BODY_TYPES:
            if kind == 79:
                omitted_assets.append({
                    'asset_id': aid, 'asset_type': kind, 'name': name,
                    'reason': 'DynamicHead MeshPart requires R15; classic/default R6 head retained',
                })
                continue
            if kind in (27, 28, 29, 30, 31) and model_root is not None:
                path = Path(model_root) / f'{aid}.rbxm'
                if path.is_file():
                    try:
                        r6_manifests[aid] = describe(path, kind, 'R6')
                    except ValueError as error:
                        omitted_assets.append({
                            'asset_id': aid, 'asset_type': kind, 'name': name,
                            'reason': f'No R6 CharacterMesh equivalent in cached model ({error})',
                        })
                        continue
            elif kind in (27, 28, 29, 30, 31):
                notes.append({
                    'asset_id': aid, 'asset_type': kind,
                    'note': 'R6 CharacterMesh compatibility requires cached RBXM or engine CreateHumanoidModelFromDescriptionAsync validation',
                })

        if not spec['supports_layered'] and ('order' in asset.get('meta', {}) or 'puffiness' in asset.get('meta', {})):
            cleaned = copy.deepcopy(asset)
            cleaned['meta'] = {k: v for k, v in cleaned['meta'].items() if k not in ('order', 'puffiness')}
            kept_assets.append(cleaned)
            notes.append({'asset_id': aid, 'note': 'Stripped R15 layering metadata for R6 projection'})
            continue

        kept_assets.append(copy.deepcopy(asset))

    adapted_scales = {}
    omitted_scales = {}
    for key, value in (canonical.get('scales') or {}).items():
        if not spec['supports_r15_scales'] and key in R6_INCOMPATIBLE_SCALES:
            omitted_scales[key] = value
            continue
        adapted_scales[key] = value

    adapted = {
        'playerAvatarType': spec['engine_rig'],
        'assets': kept_assets,
        'scales': adapted_scales,
    }
    colors = avatar_model.rgb_colors(canonical)
    if colors:
        adapted['bodyColors'] = colors

    from studio_avatar_fixture import description
    desc = description(adapted, {k: v for k, v in layering.items() if k in {a.get('id') for a in kept_assets}})
    if spec['requires_initial_spawn_only']:
        notes.append({
            'note': 'SLIM platform avatars cache initial spawn appearance; post-spawn mutations are not reflected in SLIM LODs',
        })

    return {
        'target': target,
        'label': spec['label'],
        'engine_rig': spec['engine_rig'],
        'joint_mode': spec['joint_mode'],
        'requires_initial_spawn_only': spec['requires_initial_spawn_only'],
        'requires_controlled_experience': spec['requires_controlled_experience'],
        'source_fingerprint': avatar_model.fingerprint(canonical),
        'adapted_model': adapted,
        'description': desc,
        'omitted_assets': omitted_assets,
        'omitted_scales': omitted_scales,
        'r6_manifests': r6_manifests,
        'notes': notes,
        'ready_for_engine_description': len(desc['unsupported']) == 0,
    }


def build_compatibility_matrix(model, model_root=None):
    """Build projections across all supported rig targets for one canonical avatar."""
    canonical = avatar_model.canonical(model)
    return {
        'source_fingerprint': avatar_model.fingerprint(canonical),
        'source_rig': canonical.get('playerAvatarType', 'R15'),
        'asset_count': len(canonical.get('assets', [])),
        'targets': {
            target: adapt_avatar_for_target(canonical, target, model_root=model_root)
            for target in TARGET_SPECS
        },
    }
