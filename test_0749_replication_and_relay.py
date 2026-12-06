"""Tests for 0.749 ea/a9-LZ4 replication, full outfit replacement, and QUIC relay injection."""
import json
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import lz4.block
from aioquic.quic.crypto import CryptoPair

import body_0749
import body_assets
import build_game_skin_plan as builder
import decode_game_instances as decoder
import game_skin_relay as relay_mod
import prepare_game_skin_test as preparation
import replication_layout as layout_mod
from core.state import DecoderState, NetworkSchema, SchemaInstance, SchemaProperty
from decode_game_instances import _decode_ea_packet, candidate, decompress_transport_packet
from game_skin_relay import GameSkinRelay, _encode_varuint, append_accessories, frames, vint

ROOT = Path(__file__).resolve().parent
BASEPLATE_CAPTURE = ROOT / 'diagnostics/game-udp/20261202-145259_6dc09904'
SUKUNA_FIXTURES = (80586485332422, 100248683147631, 100109262427299, 105191007452634, 74827642361405)


def synthetic_schema():
    specs = {
        'Player': [('Name', 49), ('UserId', 44), ('Character', 28)],
        'Model': [('Name', 49)],
        'Humanoid': [('Name', 49)],
        'HumanoidDescription': [('EmotesDataInternal', 2), ('EquippedEmotesDataInternal', 2), ('MoodAnimation', 44), ('Name', 49)],
        'BodyColors': [
            ('HeadColor3', 19), ('TorsoColor3', 19), ('LeftArmColor3', 19),
            ('RightArmColor3', 19), ('LeftLegColor3', 19), ('RightLegColor3', 19),
        ],
        'AccessoryDescription': [('AssetId', 44), ('Instance', 28)],
        'Part': [
            ('Anchored', 9), ('CanCollide', 9), ('CanQuery', 9), ('CanTouch', 9),
            ('Massless', 9), ('RootPriority', 10), ('CFrame', 27), ('size', 22),
            ('Color3uint8', 20), ('Name', 49), ('numExpectedDirectChildren', 10),
        ],
        'MeshPart': [
            ('Anchored', 9), ('CanCollide', 9), ('CanQuery', 9), ('CanTouch', 9),
            ('Massless', 9), ('RootPriority', 10), ('CFrame', 27), ('size', 22),
            ('Color3uint8', 20), ('MeshContent', 61), ('TextureContent', 61),
            ('InitialSize', 22), ('JointOffset', 22), ('HasJointOffset', 9),
            ('HasSkinnedMesh', 9), ('DoubleSided', 9), ('RenderFidelityReplicate', 7),
            ('Name', 49), ('numExpectedDirectChildren', 10),
        ],
        'Attachment': [('CFrame', 27), ('Name', 49)],
        'Weld': [('Part0', 28), ('Part1', 28), ('C0', 27), ('C1', 27), ('Enabled', 9), ('Name', 49)],
        'WrapLayer': [
            ('Order', 10), ('CageMeshContent', 61), ('ReferenceMeshContent', 61),
            ('HSRAssetId', 33), ('Name', 49),
        ],
        'Accessory': [
            ('AccessoryType', 7), ('BackendAccoutrementState', 10), ('Name', 49),
            ('SourceAssetId', 44), ('numExpectedDirectChildren', 10),
        ],
        'Shirt': [('ShirtTemplateContent', 61), ('Name', 49)],
        'Pants': [('PantsTemplateContent', 61), ('Name', 49)],
        'ShirtGraphic': [('TextureContent', 61), ('Name', 49)],
    }
    instances = []
    all_props = []
    for class_id, (class_name, prop_defs) in enumerate(specs.items()):
        cls_props = []
        for prop_name, type_id in prop_defs:
            prop = SchemaProperty(
                name=prop_name,
                type_id=type_id,
                type_name=f't{type_id}',
                enum_id=0,
                network_id=len(all_props),
                instance_name=class_name,
            )
            all_props.append(prop)
            cls_props.append(prop)
        instances.append(SchemaInstance(name=class_name, network_id=class_id, unknown=0, properties=cls_props))
    return NetworkSchema(
        instances=instances,
        properties=all_props,
        content_prefixes=['rbxassetid://', 'https://www.roblox.com/', 'https://www.roblox.com/asset/?id='],
    )


def wrap_a9(packet):
    compressed = lz4.block.compress(packet, store_size=False)
    return b'\xa9' + _encode_varuint(len(packet)) + compressed


def build_synthetic_0749_capture(root, local_avatar, models=()):
    capture = root / 'diagnostics/game-udp/cap-0749'
    payloads = capture / 'payloads'
    payloads.mkdir(parents=True)
    models_dir = root / 'diagnostics/avatar-models'
    models_dir.mkdir(parents=True)
    for asset_id, content in models:
        (models_dir / f'{asset_id}.rbxm').write_text(content, encoding='utf-8')

    schema = synthetic_schema()
    state = DecoderState(schema=schema)
    state.save_schema(capture / 'network-schema.json')

    uid = 4242
    (root / 'diagnostics/local-inventory.json').write_text(json.dumps({
        'activeUserId': uid,
        'localAvatars': {str(uid): local_avatar},
    }), encoding='utf-8')

    # Server instances created in 0xe1/0xe7/0x64 stream
    char_id = 100
    player_id = 90
    humanoid_id = 101
    desc_id = 102
    acc_desc_id = 103
    body_colors_id = 104
    torso_id = 105
    head_id = 106
    attach_id = 107
    shirt_id = 108
    pants_id = 109
    hair_id = 110
    temp_part_id = 111

    ident_cframe = {'position': [0, 0, 0], 'rotation': [1, 0, 0, 0, 1, 0, 0, 0, 1]}
    records = [
        builder.make_instance(schema, 'Player', player_id, 1, {'Name': 'PlayerOne', 'UserId': uid}, new_tag=0xe1),
        builder.make_instance(schema, 'Model', char_id, 2, {'Name': 'PlayerOne'}, new_tag=0xe1),
        builder.make_instance(schema, 'Humanoid', humanoid_id, char_id, {'Name': 'Humanoid'}, new_tag=0xe1),
        builder.make_instance(schema, 'HumanoidDescription', desc_id, humanoid_id, {'MoodAnimation': 10647852134}, new_tag=0xe1),
        builder.make_instance(schema, 'AccessoryDescription', acc_desc_id, desc_id, {'AssetId': 1772336109}, new_tag=0xe1),
        builder.make_instance(schema, 'BodyColors', body_colors_id, char_id, {
            'HeadColor3': [0.99, 0.91, 0.55],
            'TorsoColor3': [0.96, 0.80, 0.19],
            'LeftArmColor3': [0.99, 0.91, 0.55],
            'RightArmColor3': [0.99, 0.91, 0.55],
            'LeftLegColor3': [0.43, 0.60, 0.79],
            'RightLegColor3': [0.43, 0.60, 0.79],
        }, new_tag=0xe1),
        builder.make_instance(schema, 'MeshPart', torso_id, char_id, {'Name': 'UpperTorso', 'Color3uint8': [245, 205, 48]}, new_tag=0xe1),
        builder.make_instance(schema, 'MeshPart', head_id, char_id, {'Name': 'Head', 'Color3uint8': [253, 234, 141]}, new_tag=0xe1),
        builder.make_instance(schema, 'Attachment', attach_id, torso_id, {'Name': 'BodyFrontAttachment', 'CFrame': ident_cframe}, new_tag=0xe1),
        builder.make_instance(schema, 'Shirt', shirt_id, char_id, {'Name': 'Shirt', 'ShirtTemplateContent': 'rbxassetid://4047884910'}, new_tag=0xe1),
        builder.make_instance(schema, 'Pants', pants_id, char_id, {'Name': 'Pants', 'PantsTemplateContent': 'rbxassetid://382537568'}, new_tag=0xe1),
        builder.make_instance(schema, 'Accessory', hair_id, char_id, {'Name': 'BoySpaceHair'}, new_tag=0xe1),
        # Temporary instance deleted inside the same packet before Character prop update (verifies 0x64 length=6)
        builder.make_instance(schema, 'Part', temp_part_id, char_id, {'Name': 'TempPart'}, new_tag=0xe1),
        builder.make_delete_instance(temp_part_id, delete_tag=0x64),
        builder.make_prop_update(schema, player_id, 'Player', 'Character', char_id, prop_tag=0xe7),
    ]
    stream_packets = [
        b'\x97\x00',  # schema header placeholder so unknown_layout_observed is exercised
        wrap_a9(b'\xea' + b''.join(records) + b'\x00'),
    ]
    stream = bytearray(b'\x00' * 7)
    for pkt in stream_packets:
        stream.extend(vint(len(pkt)))
        stream.extend(pkt)
    (payloads / 'server-stream-15-part-0-offset-0.bin').write_bytes(bytes(stream))

    dgram_ea = wrap_a9(bytes.fromhex('eacf0100000000'))
    dgram_7 = wrap_a9(b'\xa1\x00')
    (payloads / 'datagrams.jsonl').write_text('\n'.join([
        json.dumps({'direction': 'server', 'data_hex': (b'\x07\x01\x00' + dgram_7).hex()}),
        json.dumps({'direction': 'server', 'data_hex': (b'\x07\x02\x00' + dgram_7).hex()}),
        json.dumps({'direction': 'server', 'data_hex': (b'\x05\x01\x00' + dgram_ea).hex()}),
    ]) + '\n', encoding='utf-8')

    random_hex = 'aa' * 32
    secret = b'k' * 48
    (capture / 'quic-session.json').write_text(json.dumps({
        'client_random': random_hex,
        'cid_lengths': {'True': 8, 'False': 8},
    }), encoding='utf-8')
    (capture / 'quic-session.keys').write_text(f'SERVER_TRAFFIC_SECRET_0 {random_hex} {secret.hex()}\n', encoding='utf-8')
    (capture / 'quic-report.json').write_text(json.dumps({
        'authenticated_cipher_suites': ['AES_256_GCM_SHA384'],
        'next_expected_packet_numbers': {'False': 10},
    }), encoding='utf-8')
    (capture / 'metadata.jsonl').write_text(json.dumps({'peer': ['127.0.0.1', 53640], 'from_client': False}) + '\n', encoding='utf-8')
    return capture, schema, uid, secret


def layered_accessory_xml(name='Suit', asset_name='BodyFrontAttachment', cage='rbxassetid://101', ref='rbxassetid://102', hsr='https://www.roblox.com/asset/?id=103'):
    return f'''<roblox>
  <Item class="Accessory" referent="RBX0">
    <Properties><string name="Name">{name}</string></Properties>
    <Item class="MeshPart" referent="RBX1">
      <Properties>
        <string name="Name">Handle</string>
        <Vector3 name="size"><X>1</X><Y>2</Y><Z>1</Z></Vector3>
        <Content name="MeshContent"><url>rbxassetid://201</url></Content>
        <Content name="TextureContent"><url>rbxassetid://202</url></Content>
      </Properties>
      <Item class="Attachment" referent="RBX2">
        <Properties>
          <string name="Name">{asset_name}</string>
          <CoordinateFrame name="CFrame">
            <X>0</X><Y>0</Y><Z>0</Z>
            <R00>1</R00><R01>0</R01><R02>0</R02>
            <R10>0</R10><R11>1</R11><R12>0</R12>
            <R20>0</R20><R21>0</R21><R22>1</R22>
          </CoordinateFrame>
        </Properties>
      </Item>
      <Item class="WrapLayer" referent="RBX3">
        <Properties>
          <string name="Name">HandleWrapLayer</string>
          <int name="Order">2</int>
          <Content name="CageMeshContent"><url>{cage}</url></Content>
          <Content name="ReferenceMeshContent"><url>{ref}</url></Content>
          <Content name="HSRContent"><url>{hsr}</url></Content>
        </Properties>
      </Item>
    </Item>
  </Item>
</roblox>'''


def pants_xml(uri='http://www.roblox.com/asset/?id=99901'):
    return f'<roblox><Item class="Pants"><Properties><string name="Name">Pants</string><Content name="PantsTemplate"><url>{uri}</url></Content></Properties></Item></roblox>'


class Replication0749Tests(unittest.TestCase):
    def test_decode_layout_and_build_replace_server_avatar_for_0749_protocol(self):
        avatar = {
            'assets': [
                {'id': 5001, 'name': 'R6 - Torso', 'assetType': {'id': 27}},
                {'id': 5002, 'name': 'Custom Suit', 'assetType': {'id': 65}},
                {'id': 5003, 'name': 'Custom Pants', 'assetType': {'id': 12}},
                {'id': 5004, 'name': 'New Mood', 'assetType': {'id': 78}},
            ],
            'bodyColors': {
                'headColor': '111111', 'torsoColor': '222222', 'leftArmColor': '333333',
                'rightArmColor': '444444', 'leftLegColor': '555555', 'rightLegColor': '666666',
            },
            'scales': {'head': 1},
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture, schema, uid, _secret = build_synthetic_0749_capture(
                root,
                avatar,
                models=[(5002, layered_accessory_xml()), (5003, pants_xml())],
            )
            with patch.object(decoder, 'ROOT', root), patch.object(builder, 'ROOT', root):
                layout = layout_mod.inspect_layout(capture)
                self.assertEqual(layout['stream_unwrapped_tags'].get('a9->ea'), 1)
                self.assertEqual(layout['known_ea_envelopes'], 2)

                report = decoder.decode(capture)
                self.assertEqual(report['replication_protocol'], 'ea_lz4')
                self.assertIsNone(report['decode_blocker'])
                self.assertEqual(report['own_character_reference'], 'p:0x00000064')
                self.assertNotIn('p:0x0000006F', {x['reference'] for x in json.loads((capture / 'own-character-candidates.json').read_text())})

                # Strict mode leaves unsupported body in unsupported_selected_assets.
                strict_res = builder.build(capture, clothing_mode='isolated-new-instances', write_output=False)
                self.assertEqual([x['asset_id'] for x in strict_res['unsupported_selected_assets']], [5001])

                # Server body fallback mode accepts body omission without offline rig preview.
                res = builder.build(
                    capture,
                    clothing_mode='isolated-new-instances',
                    allow_server_body_fallback=True,
                    write_output=False,
                    return_plan=True,
                )
                plan = res.pop('prepared_plan')
                self.assertEqual(res['replication_protocol'], 'ea_lz4')
                self.assertEqual(plan['datagram_flow_id'], 5)
                self.assertEqual(res['unsupported_selected_assets'], [])
                self.assertEqual([x['asset_id'] for x in res['omitted_body_assets']], [5001])
                self.assertEqual(res['added_body_parts'], [])
                self.assertIsNone(res['body_preview'])
                self.assertEqual([x['name'] for x in res['removed_accessories']], ["'BoySpaceHair'"])
                self.assertEqual({x['class'] for x in res['removed_clothing']}, {'Shirt', 'Pants'})
                self.assertEqual([x['asset_id'] for x in res['added_clothing']], [5003])
                self.assertEqual([x['asset_id'] for x in res['added_accessories']], [5002])
                self.assertEqual([x['asset_id'] for x in res['updated_animations']], [5004])
                self.assertTrue(any(u['target'] == 'BodyColors' and u['hex'] == '111111' for u in res['updated_body_colors']))
                self.assertTrue(any(u['target'] == 'UpperTorso' and u['hex'] == '222222' for u in res['updated_body_colors']))

                # Replay every generated 0xea batch into _decode_ea_packet and verify final state.
                replayed = {x['reference']: x for x in json.loads((capture / 'instances-candidates.json').read_text())}
                dec_state = DecoderState(); dec_state.load_schema(capture / 'network-schema.json')
                failures = Counter()
                for idx, batch_hex in enumerate(plan['payloads_hex']):
                    _decode_ea_packet(bytes.fromhex(batch_hex), idx, dec_state, replayed, failures, uid, None, None)
                self.assertEqual(dict(failures), {})

                char_children = [x for x in replayed.values() if x['parent'] == plan['character_reference']]
                child_classes_names = {(x['class'], (x.get('name') or '').strip("'")) for x in char_children}
                self.assertNotIn(('Accessory', 'BoySpaceHair'), child_classes_names)
                self.assertNotIn(('Shirt', 'Shirt'), child_classes_names)
                self.assertIn(('Accessory', 'Suit'), child_classes_names)
                self.assertEqual(sum(1 for x in char_children if x['class'] == 'Pants'), 1)

                wrap = next(x for x in replayed.values() if x['class'] == 'WrapLayer')
                wrap_props = {p['name']: p['value'] for p in wrap['properties']}
                self.assertEqual(wrap_props['CageMeshContent']['uri'], 'rbxassetid://101')
                self.assertEqual(wrap_props['ReferenceMeshContent']['uri'], 'rbxassetid://102')
                self.assertIn('asset/?id=103', str(wrap_props['HSRAssetId']))

    def test_game_skin_relay_encrypts_and_decodes_a9_lz4_ea_datagrams(self):
        avatar = {
            'assets': [
                {'id': 5002, 'name': 'Custom Suit', 'assetType': {'id': 65}},
                {'id': 5003, 'name': 'Custom Pants', 'assetType': {'id': 12}},
            ],
            'bodyColors': {'headColor': '111111', 'torsoColor': '111111', 'leftArmColor': '111111',
                           'rightArmColor': '111111', 'leftLegColor': '111111', 'rightLegColor': '111111'},
            'scales': {'head': 1},
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture, _schema, uid, secret = build_synthetic_0749_capture(
                root,
                avatar,
                models=[(5002, layered_accessory_xml()), (5003, pants_xml())],
            )
            with patch.object(decoder, 'ROOT', root), patch.object(builder, 'ROOT', root), patch.object(relay_mod, 'ROOT', root):
                decoder.decode(capture)
                res = builder.build(capture, clothing_mode='isolated-new-instances', write_output=True, return_plan=True)
                plan_path = root / 'diagnostics/game-skin-plan.json'
                plan = json.loads(plan_path.read_text())
                plan['enabled'] = True
                plan_path.write_text(json.dumps(plan))

                sender = CryptoPair()
                sender.send.setup(cipher_suite=relay_mod.CipherSuite.AES_256_GCM_SHA384, secret=secret, version=1)
                verifier = CryptoPair()
                verifier.recv.setup(cipher_suite=relay_mod.CipherSuite.AES_256_GCM_SHA384, secret=secret, version=1)

                relay = GameSkinRelay()
                replayed = {x['reference']: x for x in json.loads((capture / 'instances-candidates.json').read_text())}
                dec_state = DecoderState(); dec_state.load_schema(capture / 'network-schema.json')
                failures = Counter()

                flow_obj = SimpleNamespace(server_conn=SimpleNamespace(address=('127.0.0.1', 53640)))
                pn = 10
                inner_plain = b'\x05\x01\x00' + wrap_a9(bytes.fromhex('eacf0100000000'))
                for _ in range(len(plan['payloads_hex'])):
                    quic_plain = b'\x31' + vint(len(inner_plain)) + inner_plain
                    wire_hdr = bytes([0x40]) + (b's' * 8) + pn.to_bytes(1, 'big')
                    encrypted = sender.send.encrypt_packet(wire_hdr, quic_plain, pn)
                    out_wire = relay.process(flow_obj, SimpleNamespace(content=encrypted, from_client=False))
                    _hdr, dec_plain, dec_pn, _ = verifier.recv.decrypt_packet(out_wire, 1 + 8, pn)
                    self.assertEqual(dec_pn, pn)
                    datagrams = [d for _s, _e, _k, d in frames(dec_plain) if d is not None]
                    self.assertEqual(len(datagrams), 1)
                    self.assertEqual(datagrams[0][:3], b'\x05\x01\x00')
                    unwrapped = decompress_transport_packet(datagrams[0][3:])
                    self.assertTrue(unwrapped.startswith(b'\xea\xcf'))
                    self.assertTrue(unwrapped.endswith(b'\x00'))
                    _decode_ea_packet(b'\xea' + unwrapped[6:], pn, dec_state, replayed, failures, uid, None, None)
                    pn += 1

                self.assertEqual(dict(failures), {})
                self.assertTrue(relay.sent)
                # Finishing the appearance must not stop counter observation;
                # the next respawn can occur far beyond the capture's epoch.
                live_pn=pn+200
                live_header=bytes([0x41])+(b's'*8)+(live_pn&65535).to_bytes(2,'big')
                idle_packet=sender.send.encrypt_packet(live_header,b'\x01',live_pn)
                self.assertEqual(relay.process(flow_obj,SimpleNamespace(content=idle_packet,from_client=False)),idle_packet)
                self.assertEqual(relay.expected[False],live_pn+1)
                status = json.loads((root / 'diagnostics/game-skin-status.json').read_text())
                self.assertEqual(status['phase'], 'sent')
                self.assertFalse(status['appearance_verified'])
                self.assertEqual(len(res['prepared_plan']['payloads_hex']), status['sent_batches'])

    def test_game_skin_relay_accepts_payloads_hex_without_legacy_payload_hex(self):
        avatar = {'assets': [{'id': 5002, 'name': 'Custom Suit', 'assetType': {'id': 65}}]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture, _schema, _uid, _secret = build_synthetic_0749_capture(
                root,
                avatar,
                models=[(5002, layered_accessory_xml())],
            )
            with patch.object(decoder, 'ROOT', root), patch.object(builder, 'ROOT', root), patch.object(relay_mod, 'ROOT', root):
                decoder.decode(capture)
                builder.build(capture, write_output=True)
                plan_path = root / 'diagnostics/game-skin-plan.json'
                plan = json.loads(plan_path.read_text())
                plan.pop('payload_hex', None)
                plan['enabled'] = True
                plan_path.write_text(json.dumps(plan))
                relay = GameSkinRelay()
                self.assertTrue(relay.load())
                status = json.loads((root / 'diagnostics/game-skin-status.json').read_text())
                self.assertEqual(status['phase'], 'armed')

    def test_game_skin_relay_tracks_non_power_of_two_one_byte_pn_epochs(self):
        avatar = {'assets': [{'id': 5002, 'name': 'Custom Suit', 'assetType': {'id': 65}}]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture, _schema, _uid, secret = build_synthetic_0749_capture(
                root,
                avatar,
                models=[(5002, layered_accessory_xml())],
            )
            with patch.object(decoder, 'ROOT', root), patch.object(builder, 'ROOT', root), patch.object(relay_mod, 'ROOT', root):
                decoder.decode(capture)
                builder.build(capture, write_output=True)
                plan_path = root / 'diagnostics/game-skin-plan.json'
                plan = json.loads(plan_path.read_text())
                plan['enabled'] = True
                plan['expected_packet_numbers'] = {'False': 10}
                plan_path.write_text(json.dumps(plan))

                sender = CryptoPair()
                sender.send.setup(cipher_suite=relay_mod.CipherSuite.AES_256_GCM_SHA384, secret=secret, version=1)
                verifier = CryptoPair()
                verifier.recv.setup(cipher_suite=relay_mod.CipherSuite.AES_256_GCM_SHA384, secret=secret, version=1)

                relay = GameSkinRelay()
                flow_obj = SimpleNamespace(server_conn=SimpleNamespace(address=('127.0.0.1', 53640)))
                # 10 + 3*256 = 778 (non-power-of-two epoch jump across 1-byte pn encoding)
                pn = 778
                inner_plain = b'\x05\x01\x00' + wrap_a9(bytes.fromhex('eacf0100000000'))
                quic_plain = b'\x31' + vint(len(inner_plain)) + inner_plain
                wire_hdr = bytes([0x40]) + (b's' * 8) + bytes([pn & 0xff])
                encrypted = sender.send.encrypt_packet(wire_hdr, quic_plain, pn)
                out_wire = relay.process(flow_obj, SimpleNamespace(content=encrypted, from_client=False))
                _hdr, _dec_plain, dec_pn, _ = verifier.recv.decrypt_packet(out_wire, 1 + 8, pn)
                self.assertEqual(dec_pn, pn)
                self.assertTrue(relay.sent)

    @unittest.skipUnless(
        (BASEPLATE_CAPTURE / 'payloads').exists()
        and all((ROOT / f'diagnostics/avatar-models/{aid}.rbxm').exists() for aid in SUKUNA_FIXTURES),
        'Baseplate 0.749 capture and Sukuna/Christmas outfit fixtures required',
    )
    def test_baseplate_0749_capture_and_sukuna_outfit_round_trip(self):
        avatar = {
            'playerAvatarType': 'R15',
            'bodyColors': {k: '111111' for k in ('headColor', 'torsoColor', 'leftArmColor', 'rightArmColor', 'leftLegColor', 'rightLegColor')},
            'scales': {'head': 1},
            'assets': [
                {'id': 113567168434076, 'name': 'R6 - Torso', 'assetType': {'id': 27}},
                {'id': 78241712099906, 'name': 'R6 - Right Arm', 'assetType': {'id': 28}},
                {'id': 84780766579093, 'name': 'R6 - Left Arm', 'assetType': {'id': 29}},
                {'id': 94305080976284, 'name': 'R6 - Left Leg', 'assetType': {'id': 30}},
                {'id': 129745759021553, 'name': 'R6 - Right Leg', 'assetType': {'id': 31}},
                {'id': 101490994547910, 'name': 'R6 - Dynamic Head', 'assetType': {'id': 79}},
                {'id': 14618207727, 'name': 'Default Mood', 'assetType': {'id': 78}},
                {'id': 74827642361405, 'name': 'vkei', 'assetType': {'id': 12}},
                {'id': 100109262427299, 'name': 'Tongue', 'assetType': {'id': 42}},
                {'id': 105191007452634, 'name': 'Hollow Shoulder Buddy (L)', 'assetType': {'id': 44}},
                {'id': 80586485332422, 'name': 'Christmas Boy Avatar ', 'assetType': {'id': 65}},
                {'id': 100248683147631, 'name': 'Vintage Hip Hop White N Black Jeans', 'assetType': {'id': 66}},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture = root / 'diagnostics/game-udp/baseplate'
            shutil.copytree(BASEPLATE_CAPTURE, capture)
            shutil.copytree(ROOT / 'diagnostics/avatar-models', root / 'diagnostics/avatar-models')
            (root / 'diagnostics/local-inventory.json').write_text(json.dumps({
                'activeUserId': 12092271518,
                'localAvatars': {'12092271518': avatar},
                'localAvatarConfigurations': {'12092271518': {'emotes': [{'position': 1, 'assetId': 3576686446, 'assetName': 'Hello'}]}},
            }), encoding='utf-8')
            with patch.object(decoder, 'ROOT', root), patch.object(builder, 'ROOT', root):
                report = decoder.decode(capture)
                self.assertEqual(report['replication_protocol'], 'ea_lz4')
                self.assertEqual(report['own_character_reference'], 'p:0x0059DB56')
                self.assertIsNone(report['decode_blocker'])

                res = builder.build(
                    capture,
                    clothing_mode='isolated-new-instances',
                    allow_server_body_fallback=True,
                    write_output=False,
                    return_plan=True,
                )
                plan = res['prepared_plan']
                self.assertEqual(res['unsupported_selected_assets'], [])
                self.assertEqual(len(res['omitted_body_assets']), 6)
                self.assertEqual(plan['datagram_flow_id'], 5)
                self.assertTrue(all(len(bytes.fromhex(h)) <= 900 for h in plan['payloads_hex']))
                self.assertIn("'BoySpaceHair'", [x['name'] for x in res['removed_accessories']])

                dec_state = DecoderState(); dec_state.load_schema(capture / 'network-schema.json')
                for cls in dec_state.schema.instances:
                    for prop in cls.properties:
                        prop.enum_id = ((prop.enum_id & 255) << 8) | (prop.enum_id >> 8)
                replayed = {x['reference']: x for x in json.loads((capture / 'instances-candidates.json').read_text())}
                failures = Counter()
                for idx, batch_hex in enumerate(plan['payloads_hex']):
                    batch = bytes.fromhex(batch_hex)
                    _decode_ea_packet(batch, idx, dec_state, replayed, failures, 12092271518, None, None)
                    relayed = append_accessories(
                        b'\x31\x1e\x05\x01\x00' + bytes.fromhex('a91db4eafe10e2784907000000000800a000000000010000000000'),
                        batch,
                        flow_id=5,
                        max_growth=1350,
                    )
                    self.assertIsNotNone(relayed)
                self.assertEqual(dict(failures), {})

    @unittest.skipUnless(BASEPLATE_CAPTURE.exists() and (ROOT / 'diagnostics/avatar-models/101490994547910.rbxm').exists(), 'Real 0.749 baseplate capture and cached R6-style models required')
    def test_0749_live_body_and_head_plan_builds_round_trips_and_loads_into_relay(self):
        avatar = {
            'playerAvatarType': 'R15',
            'scales': {'height': 1.0, 'width': 1.0, 'depth': 1.0, 'head': 1.0, 'proportion': 0.0, 'bodyType': 0.0},
            'bodyColors': {k: '111111' for k in ('headColor', 'torsoColor', 'leftArmColor', 'rightArmColor', 'leftLegColor', 'rightLegColor')},
            'assets': [
                {'id': 113567168434076, 'name': 'R6 - Torso', 'assetType': {'id': 27}},
                {'id': 78241712099906, 'name': 'R6 - Right Arm', 'assetType': {'id': 28}},
                {'id': 84780766579093, 'name': 'R6 - Left Arm', 'assetType': {'id': 29}},
                {'id': 94305080976284, 'name': 'R6 - Left Leg', 'assetType': {'id': 30}},
                {'id': 129745759021553, 'name': 'R6 - Right Leg', 'assetType': {'id': 31}},
                {'id': 101490994547910, 'name': 'R6 - Dynamic Head', 'assetType': {'id': 79}},
                {'id': 74827642361405, 'name': 'vkei', 'assetType': {'id': 12}},
                {'id': 100109262427299, 'name': 'Tongue', 'assetType': {'id': 42}},
                {'id': 105191007452634, 'name': 'Hollow Shoulder Buddy (L)', 'assetType': {'id': 44}},
                {'id': 14618207727, 'name': 'Default Mood', 'assetType': {'id': 78}},
                {'id': 80586485332422, 'name': 'Christmas Boy Avatar ', 'assetType': {'id': 65}},
                {'id': 100248683147631, 'name': 'Vintage Hip Hop White N Black Jeans', 'assetType': {'id': 66}},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture = root / 'diagnostics/game-udp/baseplate'
            shutil.copytree(BASEPLATE_CAPTURE, capture)
            shutil.copytree(ROOT / 'diagnostics/avatar-models', root / 'diagnostics/avatar-models')
            (root / 'diagnostics/local-inventory.json').write_text(json.dumps({
                'activeUserId': 12092271518,
                'localAvatars': {'12092271518': avatar},
                'localAvatarConfigurations': {'12092271518': {'emotes': [{'position': 1, 'assetId': 3576686446, 'assetName': 'Hello'}]}},
            }), encoding='utf-8')
            with patch.object(decoder, 'ROOT', root), patch.object(builder, 'ROOT', root):
                decoder.decode(capture)
                res = builder.build(
                    capture,
                    clothing_mode='isolated-new-instances',
                    live_body_mode='r15-0749',
                    write_output=False,
                    return_plan=True,
                )
                plan = res['prepared_plan']
                self.assertEqual(res['unsupported_selected_assets'], [])
                self.assertEqual(res['omitted_body_assets'], [])
                self.assertEqual(res['added_body_parts'], [])
                self.assertEqual(len(res['replaced_body_parts']), 15)
                self.assertEqual(plan['execution_scope'], 'live_0749_r15_body')
                self.assertTrue(all(len(bytes.fromhex(h)) <= 900 for h in plan['payloads_hex']))

                dec_state = DecoderState(); dec_state.load_schema(capture / 'network-schema.json')
                for cls in dec_state.schema.instances:
                    for prop in cls.properties:
                        prop.enum_id = ((prop.enum_id & 255) << 8) | (prop.enum_id >> 8)
                replayed = {x['reference']: x for x in json.loads((capture / 'instances-candidates.json').read_text())}
                failures = Counter()
                for idx, batch_hex in enumerate(plan['payloads_hex']):
                    _decode_ea_packet(bytes.fromhex(batch_hex), idx, dec_state, replayed, failures, 12092271518, None, None)
                self.assertEqual(dict(failures), {})
                self.assertTrue(any(v['class'] == 'Model' and v.get('name') == "'XmodzLocalBodyPreview'" for v in replayed.values()))
                self.assertTrue(any(v['class'] == 'SpecialMesh' for v in replayed.values()))

                plan['enabled'] = True
                (root / 'diagnostics/game-skin-plan.json').write_text(json.dumps(plan), encoding='utf-8')
                with patch.object(game_skin_relay, 'ROOT', root):
                    self.assertTrue(game_skin_relay.GameSkinRelay().load())

    @unittest.skipUnless(BASEPLATE_CAPTURE.exists(), 'Real 0.749 baseplate capture required')
    def test_0749_live_body_mode_defers_missing_body_models_instead_of_omitting(self):
        avatar = {
            'playerAvatarType': 'R15',
            'assets': [{'id': 113567168434076, 'name': 'R6 - Torso', 'assetType': {'id': 27}}],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture = root / 'diagnostics/game-udp/baseplate'
            shutil.copytree(BASEPLATE_CAPTURE, capture)
            (root / 'diagnostics/avatar-models').mkdir(parents=True)
            (root / 'diagnostics/local-inventory.json').write_text(json.dumps({
                'activeUserId': 12092271518,
                'localAvatars': {'12092271518': avatar},
            }), encoding='utf-8')
            with patch.object(decoder, 'ROOT', root), patch.object(builder, 'ROOT', root):
                decoder.decode(capture)
                res = builder.build(
                    capture,
                    defer_missing_models=True,
                    live_body_mode='r15-0749',
                    write_output=False,
                    return_plan=True,
                )
            self.assertEqual(res['deferred_model_assets'], [113567168434076])
            self.assertEqual([x['asset_id'] for x in res['unsupported_selected_assets']], [113567168434076])
            self.assertEqual(res['omitted_body_assets'], [])


class Synthetic0749BodyTests(unittest.TestCase):
    @staticmethod
    def _schema():
        specs = {
            'Player': [('Name', 49), ('UserId', 44), ('Character', 28)],
            'Model': [('Archivable', 9), ('Name', 49), ('PrimaryPart', 28), ('numExpectedDirectChildren', 10)],
            'Humanoid': [('HipHeight', 11), ('Name', 49), ('RigType', 7), ('numExpectedDirectChildren', 10)],
            'HumanoidDescription': [('EmotesDataInternal', 2), ('EquippedEmotesDataInternal', 2), ('MoodAnimation', 44), ('Name', 49)],
            'BodyColors': [
                ('HeadColor3', 19), ('TorsoColor3', 19), ('LeftArmColor3', 19),
                ('RightArmColor3', 19), ('LeftLegColor3', 19), ('RightLegColor3', 19), ('Name', 49),
            ],
            'Part': [
                ('Anchored', 9), ('CFrame', 27), ('CanCollide', 9), ('CanQuery', 9), ('CanTouch', 9),
                ('CastShadow', 9), ('Color3uint8', 20), ('Locked', 9), ('Massless', 9), ('Name', 49),
                ('RootPriority', 10), ('SourceAssetId', 44), ('Transparency', 11), ('numExpectedDirectChildren', 10), ('size', 22),
            ],
            'MeshPart': [
                ('Anchored', 9), ('CFrame', 27), ('CanCollide', 9), ('CanQuery', 9), ('CanTouch', 9),
                ('CastShadow', 9), ('Color3uint8', 20), ('DoubleSided', 9), ('HasJointOffset', 9),
                ('HasSkinnedMesh', 9), ('InitialSize', 22), ('JointOffset', 22), ('Locked', 9),
                ('Massless', 9), ('MeshContent', 61), ('Name', 49), ('RenderFidelityReplicate', 7),
                ('SourceAssetId', 44), ('TextureContent', 61), ('Transparency', 11), ('numExpectedDirectChildren', 10), ('size', 22),
            ],
            'SpecialMesh': [
                ('MeshContent', 61), ('MeshType', 7), ('Name', 49), ('Offset', 22),
                ('Scale', 22), ('TextureContent', 61), ('VertexColor', 22), ('numExpectedDirectChildren', 10),
            ],
            'Weld': [
                ('C0', 27), ('C1', 27), ('Enabled', 9), ('Name', 49),
                ('Part0', 28), ('Part1', 28), ('numExpectedDirectChildren', 10),
            ],
            'Motor6D': [
                ('C0', 27), ('C1', 27), ('Enabled', 9), ('Name', 49),
                ('Part0', 28), ('Part1', 28), ('numExpectedDirectChildren', 10),
            ],
            'Attachment': [('CFrame', 27), ('Name', 49), ('numExpectedDirectChildren', 10)],
            'WrapTarget': [
                ('CageMeshContent', 61), ('CageOrigin', 27), ('HSRAssetId', 33),
                ('ImportOrigin', 27), ('Name', 49), ('Stiffness', 11), ('numExpectedDirectChildren', 10),
            ],
            'FaceControls': [('Name', 49), ('numExpectedDirectChildren', 10)],
            'SurfaceAppearance': [
                ('AlphaMode', 7), ('Color', 19), ('ColorMapContent', 61),
                ('EmissiveMaskContent', 61), ('MetalnessMapContent', 61),
                ('NormalMapContent', 61), ('RoughnessMapContent', 61),
                ('Name', 49), ('numExpectedDirectChildren', 10),
            ],
            'Pants': [('PantsTemplateContent', 61), ('Name', 49)],
            'CharacterMesh': [
                ('Archivable', 9), ('BaseTextureContent', 61), ('BodyPart', 7),
                ('MeshContent', 61), ('Name', 49), ('OverlayTextureContent', 61),
                ('SourceAssetId', 44), ('numExpectedDirectChildren', 10),
            ],
        }
        schema = NetworkSchema(
            content_prefixes=['rbxassetid://', 'rbxgameasset://', 'http://www.roblox.com/', 'https://www.roblox.com/', 'http://www.roblox.com/asset/?id=', 'https://www.roblox.com/asset/?id='],
            optimized_strings=['Model', 'Humanoid', 'UpperTorso', 'LowerTorso', 'Head', 'LeftUpperLeg', 'LeftLowerLeg', 'LeftFoot', 'RightUpperLeg', 'RightLowerLeg', 'RightFoot', 'XmodzLocalBodyPreview', 'XmodzBodyWeld', 'Mesh', 'FaceControls'],
        )
        pid = 0
        for cid, (cname, props) in enumerate(specs.items()):
            items = []
            for pname, tid in props:
                sp = SchemaProperty(name=pname, type_id=tid, type_name='', enum_id=0, network_id=pid, instance_name=cname)
                items.append(sp)
                schema.properties.append(sp)
                pid += 1
            schema.instances.append(SchemaInstance(name=cname, network_id=cid, unknown=0, properties=items))
        return schema

    @staticmethod
    def _own_r15_tree():
        ident = {'position': [0.0, 0.0, 0.0], 'rotation': [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]}
        cf_str = lambda x, y, z: f'Position=({x}, {y}, {z}) Rot=[1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]'
        ref = lambda i: f'p:0x{i:08X}'
        rows = [
            {'reference': ref(1), 'instance_id': 1, 'class': 'Model', 'parent': ref(0), 'name': "'Player'", 'properties': []},
            {'reference': ref(2), 'instance_id': 2, 'class': 'Humanoid', 'parent': ref(1), 'name': "'Humanoid'", 'properties': [{'name': 'HipHeight', 'value': '2.0'}]},
            {'reference': ref(3), 'instance_id': 3, 'class': 'HumanoidDescription', 'parent': ref(2), 'name': "'HumanoidDescription'", 'properties': []},
            {'reference': ref(4), 'instance_id': 4, 'class': 'Part', 'parent': ref(1), 'name': "'HumanoidRootPart'", 'properties': [{'name': 'size', 'value': '(2.0, 2.0, 1.0)'}, {'name': 'CFrame', 'value': ident}]},
            {'reference': ref(5), 'instance_id': 5, 'class': 'Attachment', 'parent': ref(4), 'name': "'RootRigAttachment'", 'properties': [{'name': 'CFrame', 'value': cf_str(0.0, -1.0, 0.0)}]},
        ]
        parts = [
            ('LowerTorso', [2.0, 0.5, 1.0], [('RootRigAttachment', (0, -0.25, 0)), ('WaistRigAttachment', (0, 0.25, 0)), ('LeftHipRigAttachment', (-0.5, -0.25, 0)), ('RightHipRigAttachment', (0.5, -0.25, 0)), ('WaistCenterAttachment', (0, -0.25, 0))], ('Root', 4, 'RootRigAttachment')),
            ('UpperTorso', [2.0, 1.5, 1.0], [('WaistRigAttachment', (0, -0.75, 0)), ('NeckRigAttachment', (0, 0.75, 0)), ('LeftShoulderRigAttachment', (-1.5, 0.35, 0)), ('RightShoulderRigAttachment', (1.5, 0.35, 0)), ('BodyFrontAttachment', (0, 0, -0.5))], ('Waist', 100, 'WaistRigAttachment')),
            ('Head', [1.2, 1.2, 1.2], [('NeckRigAttachment', (0, -0.5, 0)), ('FaceFrontAttachment', (0, 0, -0.6))], ('Neck', 200, 'NeckRigAttachment')),
            ('LeftUpperArm', [1.0, 1.0, 1.0], [('LeftShoulderRigAttachment', (0, 0.2, 0)), ('LeftElbowRigAttachment', (0, -0.2, 0))], ('LeftShoulder', 200, 'LeftShoulderRigAttachment')),
            ('LeftLowerArm', [1.0, 1.0, 1.0], [('LeftElbowRigAttachment', (0, 0.5, 0)), ('LeftWristRigAttachment', (0, -0.5, 0))], ('LeftElbow', 400, 'LeftElbowRigAttachment')),
            ('LeftHand', [1.0, 0.3, 1.0], [('LeftWristRigAttachment', (0, 0.15, 0))], ('LeftWrist', 500, 'LeftWristRigAttachment')),
            ('RightUpperArm', [1.0, 1.0, 1.0], [('RightShoulderRigAttachment', (0, 0.2, 0)), ('RightElbowRigAttachment', (0, -0.2, 0))], ('RightShoulder', 200, 'RightShoulderRigAttachment')),
            ('RightLowerArm', [1.0, 1.0, 1.0], [('RightElbowRigAttachment', (0, 0.5, 0)), ('RightWristRigAttachment', (0, -0.5, 0))], ('RightElbow', 700, 'RightElbowRigAttachment')),
            ('RightHand', [1.0, 0.3, 1.0], [('RightWristRigAttachment', (0, 0.15, 0))], ('RightWrist', 800, 'RightWristRigAttachment')),
            ('LeftUpperLeg', [1.0, 1.4, 1.0], [('LeftHipRigAttachment', (0, 0.2, 0)), ('LeftKneeRigAttachment', (0, -0.3, 0))], ('LeftHip', 100, 'LeftHipRigAttachment')),
            ('LeftLowerLeg', [1.0, 1.2, 1.0], [('LeftKneeRigAttachment', (0, 0.6, 0)), ('LeftAnkleRigAttachment', (0, -0.6, 0))], ('LeftKnee', 1000, 'LeftKneeRigAttachment')),
            ('LeftFoot', [1.0, 0.25, 1.0], [('LeftAnkleRigAttachment', (0, 0.125, 0))], ('LeftAnkle', 1100, 'LeftAnkleRigAttachment')),
            ('RightUpperLeg', [1.0, 1.4, 1.0], [('RightHipRigAttachment', (0, 0.2, 0)), ('RightKneeRigAttachment', (0, -0.3, 0))], ('RightHip', 100, 'RightHipRigAttachment')),
            ('RightLowerLeg', [1.0, 1.2, 1.0], [('RightKneeRigAttachment', (0, 0.6, 0)), ('RightAnkleRigAttachment', (0, -0.6, 0))], ('RightKnee', 1300, 'RightKneeRigAttachment')),
            ('RightFoot', [1.0, 0.25, 1.0], [('RightAnkleRigAttachment', (0, 0.125, 0))], ('RightAnkle', 1400, 'RightAnkleRigAttachment')),
        ]
        for idx, (pname, size, atts, (mname, p0_id, _)) in enumerate(parts, start=1):
            pid = idx * 100
            rows.append({'reference': ref(pid), 'instance_id': pid, 'class': 'MeshPart', 'parent': ref(1), 'name': f"'{pname}'",
                         'properties': [{'name': 'size', 'value': str(tuple(size))}, {'name': 'CFrame', 'value': ident}]})
            for a_i, (aname, apos) in enumerate(atts, start=1):
                rows.append({'reference': ref(pid + a_i), 'instance_id': pid + a_i, 'class': 'Attachment', 'parent': ref(pid),
                             'name': f"'{aname}'", 'properties': [{'name': 'CFrame', 'value': cf_str(*apos)}]})
            rows.append({'reference': ref(pid + 20), 'instance_id': pid + 20, 'class': 'Motor6D', 'parent': ref(pid),
                         'name': f"'{mname}'", 'properties': [{'name': 'C0', 'value': ident}, {'name': 'C1', 'value': ident}]})
            rows.append({'reference': ref(pid + 30), 'instance_id': pid + 30, 'class': 'WrapTarget', 'parent': ref(pid),
                         'name': f"'{pname}WrapTarget'", 'properties': []})
        return rows, ref(1)

    def test_0749_r15_body_scales_hips_motors_wraps_and_specialmesh_head(self):
        import body_0749
        import body_assets
        schema = self._schema()
        own, root_ref = self._own_r15_tree()
        frame = {'position': [0.0, 0.0, 0.0], 'rotation': [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]}

        def fake_read(path):
            stem = Path(path).stem
            if stem == '7901':
                return [
                    {'id': 0, 'class': 'SpecialMesh', 'parent': -1, 'properties': {
                        'Name': 'Mesh', 'MeshType': 5, 'MeshId': 'rbxassetid://79010',
                        'TextureId': 'rbxassetid://79011', 'Scale': [1.0, 1.0, 1.0],
                        'Offset': [0.0, 0.0, 0.0], 'VertexColor': [1.0, 1.0, 1.0]}},
                    {'id': 1, 'class': 'Vector3Value', 'parent': 0, 'properties': {'Name': 'NeckRigAttachment', 'Value': [0.0, -0.5, 0.0]}},
                    {'id': 2, 'class': 'Vector3Value', 'parent': 0, 'properties': {'Name': 'FaceFrontAttachment', 'Value': [0.0, 0.0, -0.75]}},
                ]
            rows = [{'id': 0, 'class': 'Folder', 'parent': -1, 'properties': {'Name': 'R15ArtistIntent'}}]
            by_stem = {
                '2701': [('UpperTorso', [2.0, 1.5, 1.0], [('WaistRigAttachment', [0, -0.75, 0]), ('NeckRigAttachment', [0, 0.75, 0])]),
                         ('LowerTorso', [2.0, 0.5, 1.0], [('RootRigAttachment', [0, -0.25, 0]), ('WaistRigAttachment', [0, 0.25, 0]), ('LeftHipRigAttachment', [-0.5, -0.25, 0]), ('RightHipRigAttachment', [0.5, -0.25, 0])])],
                '3001': [('LeftUpperLeg', [1.0, 2.0, 1.0], [('LeftHipRigAttachment', [0, 0.5, 0]), ('LeftKneeRigAttachment', [0, -0.5, 0])]),
                         ('LeftLowerLeg', [1.0, 1.5, 1.0], [('LeftKneeRigAttachment', [0, 0.75, 0]), ('LeftAnkleRigAttachment', [0, -0.75, 0])]),
                         ('LeftFoot', [1.0, 0.5, 1.0], [('LeftAnkleRigAttachment', [0, 0.25, 0])])],
            }
            nid = 1
            for pname, psize, patts in by_stem[stem]:
                pid = nid; nid += 1
                rows.append({'id': pid, 'class': 'MeshPart', 'parent': 0, 'properties': {
                    'Name': pname, 'size': psize, 'InitialSize': psize, 'JointOffset': [0, 0, 0],
                    'HasSkinnedMesh': True, 'MeshId': f'rbxassetid://{pid}00', 'TextureID': f'rbxassetid://{pid}01'}})
                for aname, apos in patts:
                    rows.append({'id': nid, 'class': 'Attachment', 'parent': pid, 'properties': {'Name': aname, 'CFrame': {'position': apos, 'rotation': frame['rotation']}}})
                    nid += 1
                rows.append({'id': nid, 'class': 'SurfaceAppearance', 'parent': pid, 'properties': {
                    'Name': 'SurfaceAppearance', 'AlphaMode': 0, 'Color': [0.9, 0.8, 0.7],
                    'ColorMap': f'rbxassetid://{pid}04', 'RoughnessMap': f'rbxassetid://{pid}05'}})
                nid += 1
                rows.append({'id': nid, 'class': 'WrapTarget', 'parent': pid, 'properties': {
                    'Name': f'{pname}WrapTarget', 'CageMeshId': f'rbxassetid://{pid}02',
                    'CageOrigin': frame, 'ImportOrigin': frame, 'HSRAssetId': f'https://www.roblox.com//asset/?id={pid}03', 'Stiffness': 1.0}})
                nid += 1
            return rows

        avatar = {
            'playerAvatarType': 'R15',
            'scales': {'height': 1.2, 'width': 0.8, 'depth': 1.0, 'head': 1.5, 'proportion': 0.0, 'bodyType': 0.0},
            'bodyColors': {k: 'ffaa88' for k in ('headColor', 'torsoColor', 'leftArmColor', 'rightArmColor', 'leftLegColor', 'rightLegColor')},
            'assets': [
                {'id': 2701, 'assetType': {'id': 27}},
                {'id': 3001, 'assetType': {'id': 30}},
                {'id': 7901, 'assetType': {'id': 79}},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            models_dir = Path(directory)
            for aid in (2701, 3001, 7901):
                (models_dir / f'{aid}.rbxm').write_bytes(b'stub')
            with patch.object(body_assets, 'read_model', side_effect=fake_read):
                recs, replaced, socket_atts, next_id = body_0749.construct_0749_r15_body(
                    schema, own, root_ref, avatar, models_dir, 9000000,
                    builder.make_instance, builder.make_prop_update,
                )
            self.assertEqual(len(replaced), 6)
            self.assertEqual(socket_atts['Head']['FaceFrontAttachment']['position'], [0.0, 0.0, -1.125])
            dec_state = DecoderState(schema=schema)
            replayed = {r['reference']: r for r in own}
            failures = Counter()
            for idx, batch in enumerate(builder.batch_records(recs, limit=900, envelope=b'\xea')):
                self.assertLessEqual(len(batch), 900)
                _decode_ea_packet(batch, idx, dec_state, replayed, failures, 'p:0x00000001', None, None)
            self.assertEqual(dict(failures), {})
            self.assertTrue(any(r['class'] == 'SpecialMesh' for r in replayed.values()))
            self.assertTrue(any(r['class'] == 'Model' and r.get('name') == "'XmodzLocalBodyPreview'" for r in replayed.values()))
            surfaces = [r for r in replayed.values() if r['class'] == 'SurfaceAppearance']
            self.assertEqual(len(surfaces), 5)
            self.assertTrue(any(
                p.get('name') == 'ColorMapContent' and p.get('value', {}).get('uri') == 'rbxassetid://104'
                for s in surfaces for p in s.get('properties', [])
            ))
            wrap = next(r for r in replayed.values() if r['class'] == 'WrapTarget')
            self.assertEqual(wrap.get('properties', []), [])
            with self.assertRaisesRegex(ValueError, 'Error 260'):
                builder.make_prop_update(schema, 1, 'WrapTarget', 'CageMeshContent', 'rbxassetid://102', prop_tag=0xe7)

            # R6 target rejects 0.749 R15 live body replacement instead of arming partial/broken transforms
            with patch.object(body_assets, 'read_model', side_effect=fake_read):
                with self.assertRaisesRegex(ValueError, 'R15'):
                    body_0749.construct_0749_r15_body(
                        schema, own, root_ref, {**avatar, 'playerAvatarType': 'R6'}, models_dir, 9000000,
                        builder.make_instance, builder.make_prop_update,
                    )

            # GameSkinRelay accepts live_0749_r15_body plan (unlike offline_body_preview)
            root = Path(directory)
            cap_dir = root / 'diagnostics/game-udp/sess'
            cap_dir.mkdir(parents=True)
            keyfile = cap_dir / 'quic-session.keys'
            keyfile.write_text('SERVER_TRAFFIC_SECRET_0 ' + 'ab' * 32 + ' ' + ('11' * 48) + '\n')
            batches = [b.hex() for b in builder.batch_records(recs, limit=900, envelope=b'\xea')]
            (root / 'diagnostics/game-skin-plan.json').write_text(json.dumps({
                'enabled': True, 'execution_scope': 'live_0749_r15_body', 'live_body_mode': 'r15-0749',
                'replaced_body_parts': replaced, 'added_body_parts': [], 'body_preview': None,
                'replication_protocol': 'ea_lz4', 'datagram_flow_id': 5,
                'client_random': 'ab' * 32, 'keys_file': str(keyfile),
                'expected_packet_numbers': {'False': 1}, 'server_cid_length': 8,
                'cipher_suite': 'AES_256_GCM_SHA384', 'peer': {'ip': '127.0.0.1', 'port': 55555},
                'payload_hex': batches[0], 'payloads_hex': batches, 'added_accessories': [],
            }), encoding='utf-8')
            with patch.object(relay_mod, 'ROOT', root):
                relay = GameSkinRelay()
                self.assertTrue(relay.load())
                self.assertEqual(len(relay.payloads), len(batches))

    def test_0749_r6_body_constructor_replaces_character_meshes_and_deletes_unselected(self):
        schema = self._schema()
        root_ref = 'p:0x00000001'
        own = [
            {'reference': root_ref, 'instance_id': 1, 'class': 'Model', 'parent': None, 'name': "'Player'", 'properties': []},
            {'reference': 'p:0x00000010', 'instance_id': 16, 'class': 'Humanoid', 'parent': root_ref, 'name': "'Humanoid'", 'properties': []},
        ]
        for idx, pname in enumerate(('Head', 'Torso', 'Left Arm', 'Right Arm', 'Left Leg', 'Right Leg'), start=20):
            own.append({'reference': f'p:0x000000{idx:02x}', 'instance_id': idx, 'class': 'Part', 'parent': root_ref, 'name': repr(pname), 'properties': []})
        # Existing server CharacterMeshes on Torso (1) and RightLeg (5)
        own.append({'reference': 'p:0x00000040', 'instance_id': 64, 'class': 'CharacterMesh', 'parent': root_ref, 'name': "'ServerTorsoMesh'", 'properties': [{'name': 'BodyPart', 'value': 'BodyPart=1'}]})
        own.append({'reference': 'p:0x00000041', 'instance_id': 65, 'class': 'CharacterMesh', 'parent': root_ref, 'name': "'ServerLegMesh'", 'properties': [{'name': 'BodyPart', 'value': 'BodyPart=5'}]})

        def fake_read(path):
            aid = int(Path(path).stem)
            if aid == 3101:
                return [
                    {'id': 1, 'class': 'Folder', 'parent': 0, 'properties': {'Name': 'R6'}},
                    {'id': 2, 'class': 'CharacterMesh', 'parent': 1, 'properties': {
                        'BodyPart': 5, 'MeshId': 101851696, 'BaseTextureId': 0, 'OverlayTextureId': 101851254,
                    }},
                ]
            return [
                {'id': 1, 'class': 'Folder', 'parent': 0, 'properties': {'Name': 'R15Fixed'}},
            ]

        avatar = {'playerAvatarType': 'R6', 'assets': [{'id': 3101, 'assetType': {'id': 31}}]}
        with tempfile.TemporaryDirectory() as directory:
            models_dir = Path(directory)
            (models_dir / '3101.rbxm').write_bytes(b'stub')
            (models_dir / '1701.rbxm').write_bytes(b'stub')
            with patch.object(body_assets, 'read_model', side_effect=fake_read):
                recs, replaced, _atts, next_id = body_0749.construct_0749_r6_body(
                    schema, own, root_ref, avatar, models_dir, 9000000,
                    builder.make_instance,
                    make_delete_instance=lambda iid: builder.make_delete_instance(iid, delete_tag=0x64),
                )
                self.assertEqual(len(replaced), 1)
                self.assertEqual(replaced[0]['kind'], 'CharacterMesh')
                self.assertEqual(replaced[0]['body_part'], 5)
                self.assertEqual(next_id, 9000001)
                self.assertEqual(sum(1 for r in recs if r[:1] == b'\x64'), 2)
                self.assertEqual(sum(1 for r in recs if r[:1] == b'\xe1'), 1)

                dec_state = DecoderState(schema=schema)
                replayed = {r['reference']: r for r in own}
                failures = Counter()
                for idx, batch in enumerate(builder.batch_records(recs, limit=900, envelope=b'\xea')):
                    _decode_ea_packet(batch, idx, dec_state, replayed, failures, root_ref, None, None)
                self.assertEqual(dict(failures), {})
                self.assertNotIn('p:0x00000040', replayed)
                self.assertNotIn('p:0x00000041', replayed)
                self.assertTrue(any(r['class'] == 'CharacterMesh' and r.get('name') == "'XmodzBodyRightLeg'" for r in replayed.values()))

                with self.assertRaisesRegex(ValueError, 'R6 head'):
                    body_0749.construct_0749_r6_body(
                        schema, own, root_ref, {'playerAvatarType': 'R6', 'assets': [{'id': 1701, 'assetType': {'id': 17}}]},
                        models_dir, 9000000, builder.make_instance,
                    )

    def test_build_adapts_r6_selection_to_live_r15_and_supports_live_r6_capture(self):
        schema = self._schema()
        own_r15, root_ref = self._own_r15_tree()
        own_r6 = [
            {'reference': root_ref, 'instance_id': 1, 'class': 'Model', 'parent': None, 'name': "'Player'", 'properties': []},
            {'reference': 'p:0x00000002', 'instance_id': 2, 'class': 'Humanoid', 'parent': root_ref, 'name': "'Humanoid'", 'properties': []},
        ]
        nid = 10
        for pname in ('Head', 'Torso', 'Left Arm', 'Right Arm', 'Left Leg', 'Right Leg'):
            own_r6.append({'reference': f'p:0x{nid:08x}', 'instance_id': nid, 'class': 'Part', 'parent': root_ref, 'name': repr(pname), 'properties': []})
            nid += 1

        def fake_read(path):
            aid = int(Path(path).stem)
            if aid == 3101:
                rows = [
                    {'id': 1, 'class': 'Folder', 'parent': 0, 'properties': {'Name': 'R6'}},
                    {'id': 2, 'class': 'CharacterMesh', 'parent': 1, 'properties': {
                        'BodyPart': 5, 'MeshId': 101851696, 'BaseTextureId': 0, 'OverlayTextureId': 101851254,
                    }},
                    {'id': 10, 'class': 'Folder', 'parent': 0, 'properties': {'Name': 'R15ArtistIntent'}},
                ]
                cur = 11
                for pname in ('RightUpperLeg', 'RightLowerLeg', 'RightFoot'):
                    pid = cur; cur += 1
                    rows.append({'id': pid, 'class': 'MeshPart', 'parent': 10, 'properties': {
                        'Name': pname, 'size': [0.5, 0.5, 0.5], 'InitialSize': [0.5, 0.5, 0.5],
                        'MeshId': f'rbxassetid://{pid}0', 'TextureID': f'rbxassetid://{pid}1',
                    }})
                    rows.append({'id': cur, 'class': 'Attachment', 'parent': pid, 'properties': {
                        'Name': body_assets.PRIMARY_ANCHOR[pname],
                        'CFrame': {'position': [0.0, 0.25, 0.0], 'rotation': [1, 0, 0, 0, 1, 0, 0, 0, 1]},
                    }})
                    cur += 1
                return rows
            raise AssertionError(f'Unexpected asset {aid}')

        def _make_capture(cap_dir, own_rows):
            cap_dir.mkdir(parents=True, exist_ok=True)
            DecoderState(schema=schema).save_schema(cap_dir / 'network-schema.json')
            (cap_dir / 'own-character-candidates.json').write_text(json.dumps(own_rows), encoding='utf-8')
            (cap_dir / 'instances-candidates.json').write_text(json.dumps(own_rows), encoding='utf-8')
            (cap_dir / 'replication-report.json').write_text(json.dumps({
                'own_character_reference': root_ref,
                'replication_protocol': 'ea_lz4',
            }), encoding='utf-8')
            (cap_dir / 'quic-session.json').write_text(json.dumps({'client_random': 'aa' * 32, 'cid_lengths': {'False': 8}}), encoding='utf-8')
            (cap_dir / 'quic-report.json').write_text(json.dumps({'authenticated_cipher_suites': ['AES_256_GCM_SHA384']}), encoding='utf-8')
            (cap_dir / 'quic-session.keys').write_text('SERVER_TRAFFIC_SECRET_0 ' + 'aa' * 32 + ' ' + ('11' * 48) + '\n', encoding='utf-8')
            (cap_dir / 'metadata.jsonl').write_text(json.dumps({'peer': ['127.0.0.1', 55555]}) + '\n', encoding='utf-8')
            (cap_dir / 'payloads').mkdir(exist_ok=True)
            (cap_dir / 'payloads/datagrams.jsonl').write_text('', encoding='utf-8')

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            diag = root / 'diagnostics'
            (diag / 'avatar-models').mkdir(parents=True)
            (diag / 'avatar-models/3101.rbxm').write_bytes(b'stub')
            (diag / 'local-inventory.json').write_text(json.dumps({
                'activeUserId': 42,
                'localAvatars': {'42': {'playerAvatarType': 'R6', 'assets': [{'id': 3101, 'name': 'Leg', 'assetType': {'id': 31}}]}},
            }), encoding='utf-8')
            cap_r15 = diag / 'game-udp/r15'
            cap_r6 = diag / 'game-udp/r6'
            _make_capture(cap_r15, own_r15)
            _make_capture(cap_r6, own_r6)

            with patch.object(builder, 'ROOT', root), patch.object(builder, '_data_root', return_value=diag), patch.object(body_assets, 'read_model', side_effect=fake_read), patch.object(relay_mod, '_data_root', return_value=diag):
                res_r15 = builder.build(cap_r15, write_output=False, return_plan=True, live_body_mode='r15-0749')
                self.assertEqual(res_r15['unsupported_selected_assets'], [])
                self.assertEqual(len(res_r15['replaced_body_parts']), 3)
                self.assertEqual(res_r15['live_body_rig_adapted'], {'from': 'R6', 'to': 'R15'})
                self.assertEqual(res_r15['prepared_plan']['execution_scope'], 'live_0749_r15_body')

                res_r6 = builder.build(cap_r6, write_output=False, return_plan=True, live_body_mode='r15-0749')
                self.assertEqual(res_r6['unsupported_selected_assets'], [])
                self.assertEqual(len(res_r6['replaced_body_parts']), 1)
                self.assertEqual(res_r6['replaced_body_parts'][0]['kind'], 'CharacterMesh')
                self.assertEqual(res_r6['prepared_plan']['execution_scope'], 'live_0749_r6_body')

                plan_r6 = dict(res_r6['prepared_plan'])
                plan_r6['enabled'] = True
                (diag / 'game-skin-plan.json').write_text(json.dumps(plan_r6), encoding='utf-8')
                relay = GameSkinRelay()
                self.assertTrue(relay.load())

    def test_0749_r6_body_supports_empty_r6_folder_and_specialmesh_head_and_streamed_sequences(self):
        import struct
        import zstandard
        schema = self._schema()
        root_ref = 'p:0x00000001'
        own_r6 = [
            {'reference': root_ref, 'instance_id': 1, 'class': 'Model', 'parent': None, 'name': "'Player'", 'properties': []},
            {'reference': 'p:0x00000002', 'instance_id': 2, 'class': 'Humanoid', 'parent': root_ref, 'name': "'Humanoid'", 'properties': []},
            {'reference': 'p:0x00000040', 'instance_id': 64, 'class': 'CharacterMesh', 'parent': root_ref, 'name': "'OldTorso'", 'properties': [{'name': 'BodyPart', 'value': 'BodyPart=1'}]},
        ]
        nid = 10
        for pname in ('Head', 'Torso', 'Left Arm', 'Right Arm', 'Left Leg', 'Right Leg'):
            pref = f'p:0x{nid:08x}'
            own_r6.append({'reference': pref, 'instance_id': nid, 'class': 'Part', 'parent': root_ref, 'name': repr(pname), 'properties': []})
            nid += 1
            if pname == 'Head':
                own_r6.append({'reference': f'p:0x{nid:08x}', 'instance_id': nid, 'class': 'Attachment', 'parent': pref, 'name': "'HatAttachment'", 'properties': []})
                nid += 1

        def fake_read(path):
            aid = int(Path(path).stem)
            if aid == 2702:
                return [{'id': 1, 'class': 'Folder', 'parent': 0, 'properties': {'Name': 'R6'}}]
            if aid == 7902:
                return [
                    {'id': 0, 'class': 'SpecialMesh', 'parent': -1, 'properties': {
                        'MeshId': 'rbxassetid://92177930670168', 'MeshType': 5, 'Name': 'Mesh',
                        'Offset': [0.0, 0.0, 0.0], 'Scale': [1.0, 1.0, 1.0],
                        'TextureId': 'rbxassetid://127032102848546', 'VertexColor': [1.0, 1.0, 1.0],
                    }},
                    {'id': 1, 'class': 'Vector3Value', 'parent': 0, 'properties': {'Name': 'HatAttachment', 'Value': [0.0, 0.65, 0.0]}},
                ]
            raise AssertionError(aid)

        avatar = {
            'playerAvatarType': 'R6',
            'scales': {'head': 1.2},
            'bodyColors': {'headColor': 'afadae'},
            'assets': [
                {'id': 2702, 'assetType': {'id': 27}},
                {'id': 7902, 'assetType': {'id': 79}},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            models_dir = Path(directory)
            for aid in (2702, 7902):
                (models_dir / f'{aid}.rbxm').write_bytes(b'stub')
            with patch.object(body_assets, 'read_model', side_effect=fake_read):
                with self.assertRaisesRegex(ValueError, 'CharacterMesh'):
                    body_assets.describe(models_dir / '2702.rbxm', 27, 'R6')
                recs, replaced, socket_atts, next_id = body_0749.construct_0749_r6_body(
                    schema, own_r6, root_ref, avatar, models_dir, 9000000,
                    builder.make_instance,
                    make_delete_instance=lambda iid: builder.make_delete_instance(iid, delete_tag=0x64),
                    make_prop_update=builder.make_prop_update,
                )
            self.assertEqual([(x['part_name'], x['kind']) for x in replaced], [('Torso', 'BlockyR6Default'), ('Head', 'SpecialMesh')])
            self.assertEqual(socket_atts['Head']['HatAttachment']['position'], [0.0, 0.78, 0.0])
            dec_state = DecoderState(schema=schema)
            replayed = {r['reference']: r for r in own_r6}
            failures = Counter()
            for idx, batch in enumerate(builder.batch_records(recs, limit=900, envelope=b'\xea')):
                _decode_ea_packet(batch, idx, dec_state, replayed, failures, root_ref, None, None)
            self.assertEqual(dict(failures), {})
            self.assertNotIn('p:0x00000040', replayed)
            self.assertTrue(any(r['class'] == 'SpecialMesh' for r in replayed.values()))

            # Also verify u32le NumberSequence & ColorSequence decoding in streamed_0749_candidates
            seq_schema = DecoderState(schema=schema).schema
            beam_id = len(seq_schema.instances)
            beam_props = [
                SchemaProperty(name='Color', type_id=38, type_name='ColorSequence', enum_id=0, network_id=900, instance_name='Beam'),
                SchemaProperty(name='Transparency', type_id=35, type_name='NumberSequence', enum_id=0, network_id=901, instance_name='Beam'),
            ]
            seq_schema.properties.extend(beam_props)
            seq_schema.instances.append(SchemaInstance(name='Beam', network_id=beam_id, unknown=0, properties=beam_props))
            plain = (
                b'\x01\x55\x00\x00\x00' + struct.pack('<H', beam_id)
                + b'\x00' + struct.pack('<I', 2) + struct.pack('<fffff', 0.0, 1.0, 0.5, 0.25, 0.0) * 2
                + b'\x01' + struct.pack('<I', 2) + struct.pack('<fff', 0.0, 0.5, 0.0) * 2
                + b'\xff\x01\x01\x00\x00\x00'
            )
            comp = zstandard.ZstdCompressor().compress(plain)
            pkt = b'\xea\x16\x02' + struct.pack('<II', len(comp), len(plain)) + comp
            decoded_beams = decoder.streamed_0749_candidates(pkt, DecoderState(schema=seq_schema))
            self.assertEqual(len(decoded_beams), 1)
            self.assertEqual(decoded_beams[0]['class'], 'Beam')
            self.assertEqual(len(decoded_beams[0]['properties']), 2)

    @staticmethod
    def _slim_schema():
        base = Synthetic0749BodyTests._schema()
        extra_specs = {
            'ReplicatedStorage': [('Name', 49)],
            'Folder': [('Name', 49)],
            'Shirt': [('ShirtTemplateContent', 61), ('Name', 49)],
            'ShirtGraphic': [('TextureContent', 61), ('Name', 49)],
            'Accessory': [
                ('AccessoryType', 7), ('AttachmentPoint', 27), ('BackendAccoutrementState', 10), ('Name', 49),
                ('SourceAssetId', 44), ('numExpectedDirectChildren', 10),
            ],
            'WrapLayer': [
                ('Order', 10), ('CageMeshContent', 61), ('ReferenceMeshContent', 61),
                ('HSRAssetId', 33), ('Name', 49),
            ],
            'AnimationConstraint': [('Attachment0', 28), ('Attachment1', 28), ('Name', 49)],
            'BodyPartDescription': [
                ('AssetId', 44), ('BodyPart', 34), ('Color', 19),
                ('Name', 49), ('numExpectedDirectChildren', 10),
            ],
            'AccessoryDescription': [
                ('AccessoryType', 34), ('AssetId', 44), ('IsLayered', 9),
                ('Name', 49), ('Order', 10), ('Puffiness', 11), ('numExpectedDirectChildren', 10),
            ],
        }
        instances = list(base.instances)
        all_props = list(base.properties)
        model_inst = next(i for i in instances if i.name == 'Model')
        if not any(p.name == 'PrimaryPart' for p in model_inst.properties):
            prop = SchemaProperty(name='PrimaryPart', type_id=28, type_name='Instance', enum_id=0,
                                  network_id=len(all_props), instance_name='Model')
            all_props.append(prop)
            model_inst.properties.append(prop)
        # Extend HumanoidDescription with slim appearance properties.
        hd_inst = next(i for i in instances if i.name == 'HumanoidDescription')
        for pname, tid in (
            ('Shirt', 44), ('Pants', 44), ('GraphicTShirt', 44),
            ('HeightScale', 11), ('WidthScale', 11), ('DepthScale', 11),
            ('HeadScale', 11), ('BodyTypeScale', 11), ('ProportionScale', 11),
        ):
            if not any(p.name == pname for p in hd_inst.properties):
                prop = SchemaProperty(
                    name=pname, type_id=tid, type_name=f't{tid}', enum_id=0,
                    network_id=len(all_props), instance_name='HumanoidDescription',
                )
                all_props.append(prop)
                hd_inst.properties.append(prop)
        for cls_name, prop_defs in extra_specs.items():
            if any(i.name == cls_name for i in instances):
                continue
            cls_props = []
            for prop_name, type_id in prop_defs:
                prop = SchemaProperty(
                    name=prop_name, type_id=type_id, type_name=f't{type_id}', enum_id=0,
                    network_id=len(all_props), instance_name=cls_name,
                )
                all_props.append(prop)
                cls_props.append(prop)
            instances.append(SchemaInstance(name=cls_name, network_id=len(instances), unknown=0, properties=cls_props))
        return NetworkSchema(instances=instances, properties=all_props, content_prefixes=list(base.content_prefixes))

    def test_construct_0749_slim_description_round_trip(self):
        schema = self._slim_schema()
        root_ref = 'p:0x00000100'
        hum_ref = 'p:0x00000101'
        desc_ref = 'p:0x00000102'
        own_slim = [
            {'reference': root_ref, 'instance_id': 0x100, 'class': 'Model', 'parent': None, 'name': "'SlimPlayer'", 'properties': []},
            {'reference': hum_ref, 'instance_id': 0x101, 'class': 'Humanoid', 'parent': root_ref, 'name': "'Humanoid'", 'properties': []},
            {'reference': desc_ref, 'instance_id': 0x102, 'class': 'HumanoidDescription', 'parent': hum_ref, 'name': "'HumanoidDescription'", 'properties': []},
            {'reference': 'p:0x00000103', 'instance_id': 0x103, 'class': 'BodyPartDescription', 'parent': desc_ref, 'name': "'OldBpd'", 'properties': []},
            {'reference': 'p:0x00000104', 'instance_id': 0x104, 'class': 'AccessoryDescription', 'parent': desc_ref, 'name': "'OldAd'", 'properties': []},
        ]
        avatar = {
            'playerAvatarType': 'R6',
            'scales': {'height': 1.05, 'head': 1.1},
            'bodyColors': {'headColor': '112233', 'torsoColor': '445566'},
            'assets': [
                {'id': 9001, 'name': 'Custom Head', 'assetType': {'id': 79}},
                {'id': 9002, 'name': 'Custom Torso', 'assetType': {'id': 27}},
                {'id': 9003, 'name': 'Custom Shirt', 'assetType': {'id': 11}},
                {'id': 9004, 'name': 'Custom Pants', 'assetType': {'id': 12}},
                {'id': 9005, 'name': 'Custom Hat', 'assetType': {'id': 8}},
            ],
        }
        recs, replaced_body, added_acc, next_id = body_0749.construct_0749_slim_description(
            schema, own_slim, root_ref, avatar, 9100000,
            builder.make_instance,
            builder.make_prop_update,
            lambda iid: builder.make_delete_instance(iid, delete_tag=0x64),
            builder.ACCESSORY_TYPES,
        )
        self.assertEqual([x['asset_id'] for x in replaced_body], [9001, 9002])
        self.assertEqual([x['asset_id'] for x in added_acc], [9005])
        self.assertGreater(next_id, 9100000)

        dec_state = DecoderState(schema=schema)
        replayed = {r['reference']: r for r in own_slim}
        failures = Counter()
        for idx, batch in enumerate(builder.batch_records(recs, limit=900, envelope=b'\xea')):
            _decode_ea_packet(batch, idx, dec_state, replayed, failures, root_ref, None, None)
        self.assertEqual(dict(failures), {})
        self.assertNotIn('p:0x00000103', replayed)
        self.assertNotIn('p:0x00000104', replayed)
        hd_children = [r for r in replayed.values() if r.get('parent') == desc_ref]
        self.assertEqual(len([r for r in hd_children if r['class'] == 'BodyPartDescription']), 2)
        self.assertEqual(len([r for r in hd_children if r['class'] == 'AccessoryDescription']), 1)
        hd_props = {p['name']: p['value'] for p in replayed[desc_ref]['properties']}
        self.assertEqual(hd_props['Shirt'], '9003')
        self.assertEqual(hd_props['Pants'], '9004')

    def _run_slim_capture_case(self, include_companion, accessory_attachment='HatAttachment', described_hat=False):
        schema = self._slim_schema()
        uid = 4242
        hat_xml = '''<roblox><Item class="Accessory"><Properties><string name="Name">TopHat</string></Properties>
          <Item class="Part"><Properties><string name="Name">Handle</string><Vector3 name="size"><X>1</X><Y>1</Y><Z>1</Z></Vector3></Properties>
            <Item class="Attachment"><Properties><string name="Name">HatAttachment</string>
              <CoordinateFrame name="CFrame"><X>0</X><Y>0</Y><Z>0</Z><R00>1</R00><R01>0</R01><R02>0</R02><R10>0</R10><R11>1</R11><R12>0</R12><R20>0</R20><R21>0</R21><R22>1</R22></CoordinateFrame>
            </Properties></Item>
          </Item></Item></roblox>'''
        hat_xml = hat_xml.replace('HatAttachment', accessory_attachment)
        shirt_xml = '<roblox><Item class="Shirt"><Properties><string name="Name">Shirt</string><Content name="ShirtTemplate"><url>http://www.roblox.com/asset/?id=88001</url></Content></Properties></Item></roblox>'
        avatar = {
            'playerAvatarType': 'R6',
            'scales': {'height': 1.0},
            'bodyColors': {
                'headColor': '111111', 'torsoColor': '222222', 'leftArmColor': '333333',
                'rightArmColor': '444444', 'leftLegColor': '555555', 'rightLegColor': '666666',
            },
            'assets': [
                {'id': 27001, 'name': 'Bundle Torso', 'assetType': {'id': 27}},
                {'id': 79001, 'name': 'Dynamic Head', 'assetType': {'id': 79}},
                {'id': 5003, 'name': 'Custom Shirt', 'assetType': {'id': 11}},
                {'id': 5002, 'name': 'TopHat', 'assetType': {'id': 8}},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture = root / 'diagnostics/game-udp/cap-slim'
            payloads = capture / 'payloads'
            payloads.mkdir(parents=True)
            models_dir = root / 'diagnostics/avatar-models'
            models_dir.mkdir(parents=True)
            (models_dir / '5002.rbxm').write_text(hat_xml, encoding='utf-8')
            (models_dir / '5003.rbxm').write_text(shirt_xml, encoding='utf-8')
            (models_dir / '27001.rbxm').write_bytes(b'stub')
            (models_dir / '79001.rbxm').write_bytes(b'stub')

            DecoderState(schema=schema).save_schema(capture / 'network-schema.json')
            (root / 'diagnostics/local-inventory.json').write_text(json.dumps({
                'activeUserId': uid, 'localAvatars': {str(uid): avatar},
            }), encoding='utf-8')

            char_id, hum_id, desc_id = 100, 101, 102
            records = [
                builder.make_instance(schema, 'Player', 90, 1, {'Name': 'PlayerOne', 'UserId': uid}, new_tag=0xe1),
                builder.make_instance(schema, 'Model', char_id, 2, {'Name': 'PlayerOne', 'PrimaryPart': 199}, new_tag=0xe1),
                builder.make_instance(schema, 'Humanoid', hum_id, char_id, {'Name': 'Humanoid'}, new_tag=0xe1),
                builder.make_instance(schema, 'HumanoidDescription', desc_id, hum_id, {'MoodAnimation': 10647852134}, new_tag=0xe1),
                builder.make_instance(schema, 'BodyPartDescription', 103, desc_id, {'AssetId': 999, 'BodyPart': 1}, new_tag=0xe1),
                builder.make_instance(schema, 'BodyColors', 104, char_id, {'HeadColor3': [0.5, 0.5, 0.5]}, new_tag=0xe1),
                builder.make_instance(schema, 'Shirt', 105, char_id, {'Name': 'Shirt', 'ShirtTemplateContent': 'rbxassetid://1'}, new_tag=0xe1),
                builder.make_prop_update(schema, 90, 'Player', 'Character', char_id, prop_tag=0xe7),
            ]
            if described_hat:
                records.append(builder.make_instance(schema, 'AccessoryDescription', 106, desc_id, {'AssetId': 5002}, new_tag=0xe1))
            if include_companion:
                records.extend([
                    builder.make_instance(schema, 'ReplicatedStorage', 200, 1, {'Name': 'ReplicatedStorage'}, new_tag=0xe1),
                    builder.make_instance(schema, 'Folder', 201, 200, {'Name': 'BotSkins'}, new_tag=0xe1),
                    builder.make_instance(schema, 'Model', 202, 201, {'Name': f'user_{uid}'}, new_tag=0xe1),
                    builder.make_instance(schema, 'Humanoid', 203, 202, {'Name': 'Humanoid'}, new_tag=0xe1),
                    builder.make_instance(schema, 'Part', 204, 202, {'Name': 'HumanoidRootPart'}, new_tag=0xe1),
                ])
                if described_hat:
                    records.extend([
                        builder.make_instance(schema, 'HumanoidDescription', 205, 203, {'Name': 'HumanoidDescription'}, new_tag=0xe1),
                        builder.make_instance(schema, 'AccessoryDescription', 206, 205, {'AssetId': 5002}, new_tag=0xe1),
                    ])
                r15_names = (
                    'Head', 'UpperTorso', 'LowerTorso', 'LeftUpperArm', 'LeftLowerArm', 'LeftHand',
                    'RightUpperArm', 'RightLowerArm', 'RightHand', 'LeftUpperLeg', 'LeftLowerLeg',
                    'LeftFoot', 'RightUpperLeg', 'RightLowerLeg', 'RightFoot',
                )
                ident = {'position': [0.0, 0.0, 0.0], 'rotation': [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]}
                records.append(builder.make_instance(schema, 'Attachment', 261, 204, {'Name': 'RootRigAttachment', 'CFrame': ident}, new_tag=0xe1))
                nid = 210
                aid_next = 350
                limb_atts = {
                    'Head': ['NeckRigAttachment'],
                    'UpperTorso': ['WaistRigAttachment', 'NeckRigAttachment'],
                    'LowerTorso': ['RootRigAttachment', 'WaistRigAttachment', 'LeftHipRigAttachment', 'RightHipRigAttachment'],
                    'LeftUpperLeg': ['LeftHipRigAttachment', 'LeftKneeRigAttachment'],
                    'LeftLowerLeg': ['LeftKneeRigAttachment', 'LeftAnkleRigAttachment'],
                    'LeftFoot': ['LeftAnkleRigAttachment'],
                    'RightUpperLeg': ['RightHipRigAttachment', 'RightKneeRigAttachment'],
                    'RightLowerLeg': ['RightKneeRigAttachment', 'RightAnkleRigAttachment'],
                    'RightFoot': ['RightAnkleRigAttachment'],
                }
                for pname in r15_names:
                    records.append(builder.make_instance(schema, 'MeshPart', nid, 202, {'Name': pname, 'size': [1.0, 1.0, 1.0], 'CFrame': ident}, new_tag=0xe1))
                    if pname == 'Head':
                        records.append(builder.make_instance(schema, 'Attachment', 260, nid, {'Name': 'HatAttachment', 'CFrame': ident}, new_tag=0xe1))
                    for aname in limb_atts.get(pname, ()):
                        records.append(builder.make_instance(schema, 'Attachment', aid_next, nid, {'Name': aname, 'CFrame': ident}, new_tag=0xe1)); aid_next += 1
                    records.append(builder.make_instance(schema, 'AnimationConstraint', nid + 60, nid, {'Name': f'{pname}Joint'}, new_tag=0xe1))
                    nid += 1

            stream_pkt = wrap_a9(b'\xea' + b''.join(records) + b'\x00')
            (payloads / 'server-stream-15-part-0-offset-0.bin').write_bytes(b'\x00' * 7 + vint(len(stream_pkt)) + stream_pkt)
            dgram_ea = wrap_a9(bytes.fromhex('eacf0100000000'))
            (payloads / 'datagrams.jsonl').write_text(json.dumps({'direction': 'server', 'data_hex': (b'\x05\x01\x00' + dgram_ea).hex()}) + '\n', encoding='utf-8')
            random_hex = 'aa' * 32
            (capture / 'quic-session.json').write_text(json.dumps({'client_random': random_hex, 'cid_lengths': {'True': 8, 'False': 8}}), encoding='utf-8')
            (capture / 'quic-session.keys').write_text(f'SERVER_TRAFFIC_SECRET_0 {random_hex} {("k" * 48).encode().hex()}\n', encoding='utf-8')
            (capture / 'quic-report.json').write_text(json.dumps({'authenticated_cipher_suites': ['AES_256_GCM_SHA384'], 'next_expected_packet_numbers': {'False': 10}}), encoding='utf-8')
            (capture / 'metadata.jsonl').write_text(json.dumps({'peer': ['127.0.0.1', 53640], 'from_client': False}) + '\n', encoding='utf-8')

            rot = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
            def fake_body_read(path):
                aid = int(Path(path).stem)
                mesh = lambda i, p, n: {'id': i, 'class': 'MeshPart', 'parent': p, 'properties': {'Name': n, 'MeshId': f'rbxassetid://{aid}', 'TextureID': f'rbxassetid://{aid}', 'size': [1.0, 1.0, 1.0], 'InitialSize': [1.0, 1.0, 1.0], 'JointOffset': [0.0, 0.0, 0.0], 'HasSkinnedMesh': True}}
                if aid == 27001:
                    return [
                        {'id': 0, 'class': 'Folder', 'parent': -1, 'properties': {'Name': 'R15ArtistIntent'}},
                        mesh(1, 0, 'UpperTorso'),
                        {'id': 2, 'class': 'Attachment', 'parent': 1, 'properties': {'Name': 'WaistRigAttachment', 'CFrame': {'position': [0.0, -0.5, 0.0], 'rotation': rot}}},
                        {'id': 3, 'class': 'Attachment', 'parent': 1, 'properties': {'Name': 'NeckRigAttachment', 'CFrame': {'position': [0.0, 0.5, 0.0], 'rotation': rot}}},
                        mesh(4, 0, 'LowerTorso'),
                        {'id': 5, 'class': 'Attachment', 'parent': 4, 'properties': {'Name': 'RootRigAttachment', 'CFrame': {'position': [0.0, -0.25, 0.0], 'rotation': rot}}},
                        {'id': 6, 'class': 'Attachment', 'parent': 4, 'properties': {'Name': 'WaistRigAttachment', 'CFrame': {'position': [0.0, 0.25, 0.0], 'rotation': rot}}},
                    ]
                if aid == 79001:
                    return [
                        mesh(1, -1, 'Head'),
                        {'id': 2, 'class': 'Attachment', 'parent': 1, 'properties': {'Name': 'NeckRigAttachment', 'CFrame': {'position': [0.0, -0.5, 0.0], 'rotation': rot}}},
                        {'id': 3, 'class': 'Attachment', 'parent': 1, 'properties': {'Name': 'HatAttachment', 'CFrame': {'position': [0.0, 0.5, 0.0], 'rotation': rot}}},
                    ]
                raise AssertionError(aid)

            with patch.object(decoder, 'ROOT', root), patch.object(builder, 'ROOT', root), patch.object(relay_mod, 'ROOT', root), patch.object(body_assets, 'read_model', side_effect=fake_body_read):
                report = decoder.decode(capture)
                self.assertIsNone(report['decode_blocker'])
                res = builder.build(
                    capture,
                    clothing_mode='isolated-new-instances',
                    live_body_mode='r15-0749',
                    write_output=True,
                    return_plan=True,
                )
                plan = res.pop('prepared_plan')
                self.assertEqual(plan['execution_scope'], 'live_0749_slim_description')
                self.assertEqual(res['unsupported_selected_assets'], [])
                self.assertTrue(all(len(bytes.fromhex(hx)) <= 900 for hx in plan['payloads_hex']))
                plan['enabled'] = True
                (root / 'diagnostics/game-skin-plan.json').write_text(json.dumps(plan), encoding='utf-8')
                relay = GameSkinRelay()
                self.assertTrue(relay.load())

                replayed = {x['reference']: x for x in json.loads((capture / 'instances-candidates.json').read_text())}
                dec_state = DecoderState(); dec_state.load_schema(capture / 'network-schema.json')
                failures = Counter()
                for idx, batch_hex in enumerate(plan['payloads_hex']):
                    _decode_ea_packet(bytes.fromhex(batch_hex), idx, dec_state, replayed, failures, uid, None, None)
                self.assertEqual(dict(failures), {})
                return plan, replayed

    def test_slim_shell_without_verified_mount_cannot_spawn_falling_accessories(self):
        with self.assertRaisesRegex(ValueError, 'Character attachment missing'):
            self._run_slim_capture_case(include_companion=False)

    def test_live_0749_slim_shell_with_botskins_companion_and_relay(self):
        plan, replayed = self._run_slim_capture_case(include_companion=True)
        comp_ref = plan.get('companion_character_reference')
        self.assertEqual(comp_ref, 'p:0x000000CA')
        self.assertEqual(plan['added_accessories'][0]['mount_reference'], 'p:0x000000C7')
        self.assertEqual(plan['added_accessories'][0]['mount_mode'], 'primary_part_relative')
        shell_accessories = [r for r in replayed.values() if r['class'] == 'Accessory' and r.get('parent') == 'p:0x00000064']
        self.assertEqual(len(shell_accessories), 1)
        props = {p['name']: p['value'] for p in shell_accessories[0]['properties']}
        self.assertEqual(props['BackendAccoutrementState'], '4')
        handle_refs = {r['reference'] for r in replayed.values() if r.get('parent') == shell_accessories[0]['reference'] and r['class'] == 'Part'}
        weld = next(r for r in replayed.values() if r['class'] == 'Weld' and r.get('parent') in handle_refs)
        self.assertEqual({p['name']: p['value'] for p in weld['properties']}['Part1'], 'p:0x000000C7')
        comp_children = [r for r in replayed.values() if r.get('parent') == comp_ref]
        self.assertTrue(any(r['class'] == 'Accessory' for r in comp_children))
        self.assertTrue(any(r['class'] == 'Shirt' for r in comp_children))
        preview = next(r for r in comp_children if r['class'] == 'Model' and r.get('name') == "'XmodzLocalBodyPreview'")
        preview_heads = [
            r for r in replayed.values()
            if r.get('parent') == preview['reference'] and r['class'] == 'MeshPart' and r.get('name') == "'Head'"
        ]
        self.assertEqual(len(preview_heads), 1)
        self.assertEqual({p['name']: p['value'] for p in preview_heads[0]['properties']}['MeshContent']['uri'], 'rbxassetid://79001')
        old_head = next(r for r in comp_children if r['class'] == 'MeshPart' and r.get('name') == "'Head'")
        self.assertEqual({p['name']: p['value'] for p in old_head['properties']}['Transparency'], '1.000000')

    def test_slim_companion_missing_accessory_mount_cannot_silently_arm_partial_outfit(self):
        with self.assertRaisesRegex(ValueError, 'Character attachment missing: MissingMountAttachment'):
            self._run_slim_capture_case(include_companion=True, accessory_attachment='MissingMountAttachment')

    def test_slim_description_only_accessory_is_created_on_companion_rig(self):
        plan, replayed = self._run_slim_capture_case(include_companion=True, described_hat=True)
        companion_ref = plan['companion_character_reference']
        accessories = [row for row in replayed.values()
                       if row['class'] == 'Accessory' and row.get('parent') == companion_ref]
        self.assertEqual(len(accessories), 1)
        props = {p['name']: p['value'] for p in accessories[0]['properties']}
        self.assertEqual(props['SourceAssetId'], '5002')
        handles = {row['reference'] for row in replayed.values()
                   if row.get('parent') == accessories[0]['reference'] and row['class'] == 'Part'}
        self.assertTrue(any(row['class'] == 'Weld' and row.get('parent') in handles
                            for row in replayed.values()))

    def test_ea_0x2b_multi_ref_0x1f_reparent_and_r6_head_decal_deletion(self):
        schema = self._slim_schema()
        decal_props = [
            SchemaProperty(name='Name', type_id=49, type_name='t49', enum_id=0, network_id=len(schema.properties), instance_name='Decal'),
            SchemaProperty(name='Transparency', type_id=11, type_name='t11', enum_id=0, network_id=len(schema.properties) + 1, instance_name='Decal'),
        ]
        schema.properties.extend(decal_props)
        schema.instances.append(SchemaInstance(name='Decal', network_id=len(schema.instances), unknown=0, properties=decal_props))

        import struct
        from body_assets import describe as _  # ensure module imported
        head_rec = builder.make_instance(schema, 'Part', 300, 1, {'Name': 'Head'}, new_tag=0xe1)
        folder_rec = builder.make_instance(schema, 'Folder', 301, 0, {'Name': 'Temp'}, new_tag=0xe1)
        reparent_rec = b'\x1f' + builder.ref(301) + builder.ref(1)
        batch_2b_rec = b'\x2b' + struct.pack('<I', 3) + builder.ref(500) + builder.ref(501) + builder.ref(502)
        decal_rec = builder.make_instance(schema, 'Decal', 302, 300, {'Name': 'face', 'Transparency': 0.0}, new_tag=0xe1)
        pkt = b'\xea' + folder_rec + reparent_rec + batch_2b_rec + head_rec + decal_rec + b'\x00'

        dec_state = DecoderState(schema=schema)
        decoded = {}
        failures = Counter()
        _decode_ea_packet(pkt, 0, dec_state, decoded, failures, 123, None, None)
        self.assertEqual(dict(failures), {})
        self.assertIn('p:0x0000012C', decoded)
        self.assertIn('p:0x0000012E', decoded)
        self.assertEqual(decoded['p:0x0000012D']['parent'], 'p:0x00000001')

        # Also verify construct_0749_r6_body deletes Head Decal when replacing Head
        root_ref = 'p:0x00000001'
        own_r6 = [
            {'reference': root_ref, 'instance_id': 1, 'class': 'Model', 'parent': None, 'name': "'Player'", 'properties': []},
            {'reference': 'p:0x00000002', 'instance_id': 2, 'class': 'Humanoid', 'parent': root_ref, 'name': "'Humanoid'", 'properties': []},
            {'reference': 'p:0x0000012C', 'instance_id': 300, 'class': 'Part', 'parent': root_ref, 'name': "'Head'", 'properties': []},
            {'reference': 'p:0x0000012E', 'instance_id': 302, 'class': 'Decal', 'parent': 'p:0x0000012C', 'name': "'face'", 'properties': []},
        ]
        for idx, pname in enumerate(('Torso', 'Left Arm', 'Right Arm', 'Left Leg', 'Right Leg'), start=10):
            own_r6.append({'reference': f'p:0x{idx:08X}', 'instance_id': idx, 'class': 'Part', 'parent': root_ref, 'name': repr(pname), 'properties': []})
        own_r6.append({'reference': 'p:0x00000020', 'instance_id': 32, 'class': 'Attachment', 'parent': 'p:0x0000012C', 'name': "'HatAttachment'", 'properties': []})
        avatar = {'playerAvatarType': 'R6', 'scales': {'head': 1.0}, 'bodyColors': {'headColor': 'afadae'}, 'assets': [{'id': 7902, 'assetType': {'id': 79}}]}

        def fake_read(_path):
            return [
                {'id': 0, 'class': 'SpecialMesh', 'parent': -1, 'properties': {
                    'MeshId': 'rbxassetid://921779', 'MeshType': 5, 'Name': 'Mesh',
                    'Offset': [0.0, 0.0, 0.0], 'Scale': [1.0, 1.0, 1.0],
                    'TextureId': 'rbxassetid://127032', 'VertexColor': [1.0, 1.0, 1.0],
                }},
                {'id': 1, 'class': 'Vector3Value', 'parent': 0, 'properties': {'Name': 'HatAttachment', 'Value': [0.0, 0.6, 0.0]}},
            ]

        with tempfile.TemporaryDirectory() as td, patch.object(body_assets, 'read_model', side_effect=fake_read):
            (Path(td) / '7902.rbxm').write_bytes(b'stub')
            recs, _repl, _atts, _nid = body_0749.construct_0749_r6_body(
                schema, own_r6, root_ref, avatar, Path(td), 9200000,
                builder.make_instance,
                make_delete_instance=lambda iid: builder.make_delete_instance(iid, delete_tag=0x64),
                make_prop_update=builder.make_prop_update,
            )
        replayed = {r['reference']: r for r in own_r6}
        r_fails = Counter()
        for idx, batch in enumerate(builder.batch_records(recs, limit=900, envelope=b'\xea')):
            _decode_ea_packet(batch, idx, DecoderState(schema=schema), replayed, r_fails, root_ref, None, None)
        self.assertEqual(dict(r_fails), {})
        self.assertNotIn('p:0x0000012E', replayed)

    def test_r6_game_omits_wraplayer_layered_clothing_and_keeps_rigid_accessories(self):
        schema = self._slim_schema()
        root_ref = 'p:0x00000001'
        own_r6 = [
            {'reference': root_ref, 'instance_id': 1, 'class': 'Model', 'parent': None, 'name': "'Player'", 'properties': []},
            {'reference': 'p:0x00000002', 'instance_id': 2, 'class': 'Humanoid', 'parent': root_ref, 'name': "'Humanoid'", 'properties': []},
            {'reference': 'p:0x00000003', 'instance_id': 3, 'class': 'Part', 'parent': root_ref, 'name': "'HumanoidRootPart'", 'properties': []},
            {'reference': 'p:0x00000004', 'instance_id': 4, 'class': 'Part', 'parent': root_ref, 'name': "'Head'", 'properties': []},
            {'reference': 'p:0x00000005', 'instance_id': 5, 'class': 'Part', 'parent': root_ref, 'name': "'Torso'", 'properties': []},
            {'reference': 'p:0x00000006', 'instance_id': 6, 'class': 'Part', 'parent': root_ref, 'name': "'Left Arm'", 'properties': []},
            {'reference': 'p:0x00000007', 'instance_id': 7, 'class': 'Part', 'parent': root_ref, 'name': "'Right Arm'", 'properties': []},
            {'reference': 'p:0x00000008', 'instance_id': 8, 'class': 'Part', 'parent': root_ref, 'name': "'Left Leg'", 'properties': []},
            {'reference': 'p:0x00000009', 'instance_id': 9, 'class': 'Part', 'parent': root_ref, 'name': "'Right Leg'", 'properties': []},
            {'reference': 'p:0x00000020', 'instance_id': 32, 'class': 'Attachment', 'parent': 'p:0x00000004', 'name': "'HatAttachment'", 'properties': []},
        ]
        hat_xml = '''<roblox><Item class="Accessory"><Properties><string name="Name">Crown</string></Properties>
          <Item class="Part"><Properties><string name="Name">Handle</string><Vector3 name="size"><X>1</X><Y>1</Y><Z>1</Z></Vector3></Properties>
            <Item class="Attachment"><Properties><string name="Name">HatAttachment</string>
              <CoordinateFrame name="CFrame"><X>0</X><Y>0</Y><Z>0</Z><R00>1</R00><R01>0</R01><R02>0</R02><R10>0</R10><R11>1</R11><R12>0</R12><R20>0</R20><R21>0</R21><R22>1</R22></CoordinateFrame>
            </Properties></Item>
          </Item></Item></roblox>'''

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            diag = root / 'diagnostics'
            (diag / 'avatar-models').mkdir(parents=True)
            (diag / 'avatar-models/8001.rbxm').write_text(hat_xml, encoding='utf-8')
            (diag / 'avatar-models/6501.rbxm').write_text(layered_accessory_xml(), encoding='utf-8')
            (diag / 'local-inventory.json').write_text(json.dumps({
                'activeUserId': 42,
                'localAvatars': {'42': {
                    'playerAvatarType': 'R15',
                    'assets': [
                        {'id': 6501, 'name': 'Guts Armor', 'assetType': {'id': 65}},
                        {'id': 8001, 'name': 'Black Crown', 'assetType': {'id': 8}},
                    ],
                }},
            }), encoding='utf-8')
            cap_r6 = diag / 'game-udp/r6'
            cap_r6.mkdir(parents=True)
            DecoderState(schema=schema).save_schema(cap_r6 / 'network-schema.json')
            (cap_r6 / 'own-character-candidates.json').write_text(json.dumps(own_r6), encoding='utf-8')
            (cap_r6 / 'instances-candidates.json').write_text(json.dumps(own_r6), encoding='utf-8')
            (cap_r6 / 'replication-report.json').write_text(json.dumps({
                'own_character_reference': root_ref,
                'replication_protocol': 'ea_lz4',
            }), encoding='utf-8')
            (cap_r6 / 'quic-session.json').write_text(json.dumps({'client_random': 'aa' * 32, 'cid_lengths': {'False': 8}}), encoding='utf-8')
            (cap_r6 / 'quic-report.json').write_text(json.dumps({'authenticated_cipher_suites': ['AES_256_GCM_SHA384']}), encoding='utf-8')
            (cap_r6 / 'quic-session.keys').write_text('SERVER_TRAFFIC_SECRET_0 ' + 'aa' * 32 + ' ' + ('11' * 48) + '\n', encoding='utf-8')
            (cap_r6 / 'metadata.jsonl').write_text(json.dumps({'peer': ['127.0.0.1', 55555]}) + '\n', encoding='utf-8')
            (cap_r6 / 'payloads').mkdir(exist_ok=True)
            (cap_r6 / 'payloads/datagrams.jsonl').write_text('', encoding='utf-8')

            with patch.object(builder, 'ROOT', root), patch.object(builder, '_data_root', return_value=diag):
                res = builder.build(cap_r6, write_output=False, return_plan=True, live_body_mode='r15-0749')
            self.assertEqual([a['asset_id'] for a in res['added_accessories']], [8001])
            self.assertEqual(res['unsupported_selected_assets'], [])
            self.assertTrue(any(o['asset_id'] == 6501 and 'WrapLayer' in o['reason'] for o in res['omitted_body_assets']))


if __name__ == '__main__':
    unittest.main()
