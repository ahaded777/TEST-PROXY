"""Universal Roblox character-architecture classifier and supported rendering router.

Inspects captured sessions or avatar trees across R6, R15, CustomRig, BotSkins,
AnimationConstraint, SlimReplication (0x8d), NPC-based, and partial rigs, and
selects the appropriate documented/supported XMODZ mechanism without forging
third-party game packets or misreporting preview state as live replication.
"""
from __future__ import annotations

import json
from pathlib import Path

from body_assets import classify_rig
from r6_avatar_builder import build_r6_character
from avatar_rig_adapter import adapt_avatar_for_target


def detect_character_architecture(instances, own_rows, root_ref, user_id=None, stream_tags=None):
    """Identify the complete character architecture including BotSkins/NPC/SLIM signals."""
    base = classify_rig(own_rows, root_ref)
    stream_tags = stream_tags or {}
    has_0x8d = int(stream_tags.get('8d', 0) or 0) > 0
    has_slim_service = any(r.get('class') in ('SlimReplicationService', 'SlimAnimationReplicationService') for r in instances)

    external_rig_models = []
    if user_id is not None:
        uid_token = f'user_{user_id}'
        for row in instances:
            if row.get('class') != 'Model' or row.get('reference') == root_ref:
                continue
            name = str(row.get('name', '')).strip("'\"")
            if name == uid_token or str(user_id) in name:
                children = [x for x in instances if x.get('parent') == row['reference']]
                part_count = sum(1 for c in children if c.get('class') in ('Part', 'MeshPart'))
                if part_count > 0:
                    sub_cls = classify_rig(instances, row['reference'])
                    external_rig_models.append({
                        'reference': row['reference'],
                        'name': name,
                        'parent': row.get('parent'),
                        'rig_type': sub_cls['rig_type'],
                        'joint_mode': sub_cls['joint_mode'],
                        'part_count': part_count,
                    })

    has_anim_constraint = base['joint_mode'] in ('AnimationConstraint', 'Mixed') or any(
        m['joint_mode'] in ('AnimationConstraint', 'Mixed') for m in external_rig_models
    )

    if external_rig_models and base['rig_type'] == 'SlimShell':
        architecture = 'BotSkinsExternalRig'
        representation = (
            f"Player.Character ({root_ref}) has 0 limbs while external Model "
            f"{external_rig_models[0]['name']} ({external_rig_models[0]['reference']}) holds "
            f"{external_rig_models[0]['part_count']} parts ({external_rig_models[0]['joint_mode']})"
        )
    elif has_0x8d and base['rig_type'] == 'SlimShell':
        architecture = 'SlimReplication'
        representation = f"0x8d SLIM stream ({stream_tags.get('8d', 0)} packets) with minimal Player.Character shell"
    elif base['rig_type'] == 'SlimShell':
        architecture = 'EmptyOrNPCShell'
        representation = 'No Part/MeshPart limbs replicated under Player.Character'
    elif base['rig_type'] == 'CustomRig' and has_anim_constraint:
        architecture = 'AnimationConstraintCustomRig'
        representation = f"Partial/custom rig ({base['part_count']} parts) driven by {base['joint_mode']}"
    elif base['rig_type'] == 'R15' and base['joint_mode'] == 'AnimationConstraint':
        architecture = 'AnimationConstraintR15'
        representation = '15-part R15 hierarchy driven by AnimationConstraint instead of Motor6D'
    elif base['rig_type'] == 'R6':
        architecture = 'StandardR6'
        representation = f"6-part R6 rig ({base['joint_mode']})"
    elif base['rig_type'] == 'R15':
        architecture = 'StandardR15'
        representation = f"15-part R15 rig ({base['joint_mode']})"
    else:
        architecture = 'CustomRig'
        representation = base['reason']

    return {
        'architecture': architecture,
        'representation': representation,
        'base_classification': base,
        'external_rig_models': external_rig_models,
        'uses_0x8d_slim': has_0x8d or has_slim_service,
        'slim_0x8d_packet_count': int(stream_tags.get('8d', 0) or 0),
    }


def select_supported_route(model, arch_info, *, controlled_experience=False, model_root=None):
    """Select the appropriate supported XMODZ appearance route and report exact boundaries."""
    arch = arch_info['architecture']

    if controlled_experience:
        target = 'r6' if arch == 'StandardR6' else (
            'slim_lod' if arch == 'SlimReplication' else (
                'custom_animation_constraint' if 'AnimationConstraint' in arch or arch == 'BotSkinsExternalRig' else 'standard_r15'
            )
        )
        adapted = adapt_avatar_for_target(model, target, model_root=model_root)
        return {
            'architecture': arch,
            'selected_method': 'controlled_client_cosmetic_overlay',
            'adapter_target': target,
            'supported_for_local_visual': adapted['ready_for_engine_description'],
            'replicated_to_other_players': False,
            'cosmetic_preview_available': True,
            'adapted_plan': adapted,
            'reason': 'Controlled experience executes UniversalCosmeticOverlay.client.luau locally without mutating server gameplay state',
        }

    # Third-party experience routing (strictly respecting no packet forgery / no client tampering)
    r6_check = build_r6_character(model, model_root=model_root) if arch == 'StandardR6' else None
    if arch == 'StandardR15':
        return {
            'architecture': arch,
            'selected_method': 'third_party_lobby_preview_and_experimental_r15_relay',
            'supported_for_local_visual': True,
            'replicated_to_other_players': False,
            'cosmetic_preview_available': True,
            'limitations': [
                'Experimental R15 receive-side relay requires standard R15 Motor6D Player.Character; respawns or custom scripts are unverified',
                'Other players continue to see the real Roblox account avatar',
            ],
        }

    blockers = {
        'StandardR6': 'Third-party R6 games have no documented client-script hook and XMODZ does not forge 0.749 R6 packets; R6 builder only runs in controlled/Studio places',
        'SlimReplication': 'SlimReplication (0x8d) has no public wire spec or client override API; SLIM LODs are built server/cloud-side from initial spawn HumanoidDescription',
        'BotSkinsExternalRig': 'BotSkins / external NPC-cloned rigs are owned by game-specific scripts and 0x8d/AnimationConstraint state; third-party client injection is unsupported',
        'AnimationConstraintCustomRig': 'Missing standard R15 limbs and AnimationConstraint joints prevent safe R15 relay binding without a cooperating client script',
        'AnimationConstraintR15': 'AnimationConstraint rigs omit Motor6D joints expected by the experimental R15 relay',
        'EmptyOrNPCShell': 'No standard character limbs replicated under Player.Character',
        'CustomRig': 'Non-standard character hierarchy lacks a verified third-party local replacement route',
    }
    return {
        'architecture': arch,
        'selected_method': 'lobby_and_studio_cosmetic_preview_only',
        'supported_for_local_visual': False,
        'replicated_to_other_players': False,
        'cosmetic_preview_available': True,
        'r6_preview': r6_check,
        'limitations': [
            blockers.get(arch, 'Unsupported third-party character architecture'),
            'Third-party Roblox experiences do not allow external LocalScripts without tampering with client protections',
            'Only a real Roblox account outfit change or a cooperating experience script changes in-game appearance here',
        ],
    }


def analyze_capture(capture_dir, model, *, controlled_experience=False, model_root=None):
    """Analyze a recorded UDP capture directory end-to-end."""
    cap = Path(capture_dir)
    rep = json.loads((cap / 'replication-report.json').read_text(encoding='utf-8'))
    own = json.loads((cap / 'own-character-candidates.json').read_text(encoding='utf-8'))
    instances = json.loads((cap / 'instances-candidates.json').read_text(encoding='utf-8'))
    user_id = None
    for row in instances:
        if row.get('reference') == rep.get('own_player_reference'):
            for prop in row.get('properties', []):
                if prop.get('name') in ('UserId', 'userId') and str(prop.get('value', '')).isdigit():
                    user_id = int(prop['value'])
                    break
    arch_info = detect_character_architecture(
        instances, own, rep.get('own_character_reference'),
        user_id=user_id, stream_tags=rep.get('stream_packet_tags'),
    )
    route = select_supported_route(model, arch_info, controlled_experience=controlled_experience, model_root=model_root)
    return {'capture': cap.name, 'arch_info': arch_info, 'route': route}
