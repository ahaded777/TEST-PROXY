"""Read-only, build-checked native sockets for receive-side rigid accessories.

SLIM omits limb instances from the wire graph. A root-relative approximation
cannot follow animation. This reader observes the real limb GUIDs and sockets;
ordinary replicated Welds then follow those limbs without per-frame spoofing.
No process memory is written, injected, unlocked, or made readable here.
"""
from __future__ import annotations

import ctypes
import copy
import bisect
import hashlib
import json
import math
import struct
import threading
import time
from pathlib import Path

import psutil

from atomic_game_plan import publish
from xmodz_paths import diagnostics_root

# Layout was independently checked against captured Instance GUIDs, native
# Attachment CFrames, and all eight resulting Weld.Part1 pointers in this build.
BUILD_SHA256 = '4011637bb0c8f167a263224ce1d2dc931f8b72fc325b7f57f29c1deef8db62b9'
DATAMODEL_INSTANCE_VTABLE_RVA = 120064360
MAX_IMAGE_SIZE = 300_000_000


class Unavailable(ValueError):
    """No fully validated live socket map is currently available."""


def reference(identifier):
    return f'p:0x{identifier:08X}'


def frame_from_native(data):
    if len(data) != 48:
        raise Unavailable('Incomplete socket frame')
    v = struct.unpack('<12f', data)
    if not all(math.isfinite(x) for x in v) or max(map(abs, v[9:])) >= 64:
        raise Unavailable('Invalid socket coordinates')
    r = [v[i:i+3] for i in (0, 3, 6)]
    if any(abs(sum(r[k][i]*r[k][j] for k in range(3)) - (i == j)) > .002
           for i in range(3) for j in range(3)):
        raise Unavailable('Invalid socket rotation')
    det = sum(r[0][i] * (r[1][(i+1)%3]*r[2][(i+2)%3] - r[1][(i+2)%3]*r[2][(i+1)%3]) for i in range(3))
    if abs(det-1) > .002:
        raise Unavailable('Reflected socket frame')
    return {'position': list(v[9:]), 'rotation': list(v[:9])}


class NativeReader:
    def __init__(self, pid, cache_path=None):
        if not hasattr(ctypes, 'WinDLL'):
            raise Unavailable('Native socket inspection requires Windows')
        from ctypes import wintypes as w
        process = psutil.Process(pid)
        path = Path(process.exe())
        if path.name.lower() != 'robloxplayerbeta.exe' or hashlib.sha256(path.read_bytes()).hexdigest() != BUILD_SHA256:
            raise Unavailable('Roblox build has no validated native socket layout')
        self.pid, self.created = pid, process.create_time()
        self.cache_path = cache_path
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        self.kernel.OpenProcess.restype = w.HANDLE
        self.kernel.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        self.kernel.CloseHandle.argtypes = [w.HANDLE]
        self.kernel.VirtualQueryEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
        self.kernel.VirtualQueryEx.restype = ctypes.c_size_t
        self.kernel.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
        self.kernel.CreateToolhelp32Snapshot.restype = w.HANDLE
        self.kernel.Module32FirstW.argtypes = [w.HANDLE, ctypes.c_void_p]
        class Module(ctypes.Structure):
            _fields_ = [('size', w.DWORD), ('module_id', w.DWORD), ('pid', w.DWORD),
                        ('global_use', w.DWORD), ('process_use', w.DWORD), ('base', ctypes.c_void_p),
                        ('image_size', w.DWORD), ('handle', w.HMODULE), ('name', w.WCHAR*256), ('path', w.WCHAR*260)]
        snapshot = self.kernel.CreateToolhelp32Snapshot(0x18, pid)
        try:
            entry = Module(); entry.size = ctypes.sizeof(entry)
            if not self.kernel.Module32FirstW(snapshot, ctypes.byref(entry)) or entry.name.lower() != path.name.lower():
                raise Unavailable('Roblox module identity unavailable')
            self.base, self.image_size = int(entry.base), int(entry.image_size)
        finally:
            self.kernel.CloseHandle(snapshot)
        self.handle = self.kernel.OpenProcess(0x410, False, pid)  # QUERY_INFORMATION | VM_READ
        if not self.handle:
            raise Unavailable('Read-only process access unavailable')
        self.worlds = []
        self.scan_after = None
        self.next_scan = 0
        if cache_path and cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text())
                if (cached['pid'], cached['created'], cached['build']) == (pid, self.created, BUILD_SHA256):
                    self.worlds = cached['worlds']
                    self.scan_after = cached.get('scan_after')
            except (OSError, KeyError, ValueError):
                pass

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None

    def read(self, address, length):
        if not 65536 <= address < 0x800000000000 or not 0 < length <= 1048576:
            return b''
        data = ctypes.create_string_buffer(length)
        count = ctypes.c_size_t()
        self.kernel.ReadProcessMemory(self.handle, address, data, length, ctypes.byref(count))
        return data.raw[:count.value]

    def ptr(self, address):
        data = self.read(address, 8)
        return struct.unpack('<Q', data)[0] if len(data) == 8 else 0

    def name(self, address):
        data = self.read(self.ptr(address+104), 32)
        if len(data) != 32:
            return None
        size, capacity = struct.unpack_from('<QQ', data, 16)
        if not 0 < size <= 128 or not size <= capacity <= 65536:
            return None
        value = data[:size] if capacity < 16 else self.read(struct.unpack_from('<Q', data)[0], size)
        return value.decode('ascii') if len(value) == size and all(32 <= c < 127 for c in value) else None

    def children(self, address, maximum=512):
        data = self.read(self.ptr(address+112), 16)
        if len(data) != 16:
            return []
        begin, end = struct.unpack('<QQ', data)
        if not 0 <= end-begin <= maximum*16 or (end-begin)%16:
            return []
        data = self.read(begin, end-begin)
        if len(data) != end-begin:
            return []
        out = [struct.unpack_from('<Q', data, i)[0] for i in range(0, len(data), 16)]
        return out if all(self.base < self.ptr(p) < self.base+self.image_size for p in out) else []

    def kind(self, address):
        col = self.ptr(self.ptr(address)-8)
        if not self.base < col < self.base+self.image_size:
            return None
        data = self.read(col, 24)
        if len(data) != 24:
            return None
        signature, _, _, descriptor, _, self_rva = struct.unpack('<6I', data)
        if signature != 1 or self_rva != col-self.base or not 0 < descriptor < self.image_size-112:
            return None
        raw = self.read(self.base+descriptor+16, 96).split(b'\0')[0]
        return raw.decode('ascii', 'replace')

    def guid(self, address, scope=None):
        data = self.read(address+40, 16)
        if len(data) != 16:
            raise Unavailable('Missing native instance scope')
        pointer, peer, identifier = struct.unpack('<QII', data)
        if pointer < 65536 or peer != 1 or not 0 < identifier < 0x80000000 or (scope is not None and pointer != scope):
            raise Unavailable('Native instance is outside the authenticated server scope')
        return identifier, pointer

    def discover_worlds(self):
        """Bounded scan of readable pages for this exact build's Instance vtable."""
        if time.monotonic() < self.next_scan:
            return
        self.next_scan = time.monotonic()+30
        class Region(ctypes.Structure):
            _fields_ = [('base', ctypes.c_void_p), ('allocation_base', ctypes.c_void_p),
                        ('allocation_protect', ctypes.c_uint32), ('partition', ctypes.c_uint16),
                        ('size', ctypes.c_size_t), ('state', ctypes.c_uint32),
                        ('protect', ctypes.c_uint32), ('type', ctypes.c_uint32)]
        regions = []; cursor = 65536
        while cursor < 0x800000000000:
            region = Region()
            if not self.kernel.VirtualQueryEx(self.handle, cursor, ctypes.byref(region), ctypes.sizeof(region)):
                break
            base = int(region.base or 0); size = region.size
            if size <= 0 or base+size <= cursor:
                break
            if (region.state == 0x1000 and region.type in (0x20000, 0x40000) and
                not region.protect & 0x100 and region.protect & 0xff in (2, 4, 8, 0x20, 0x40, 0x80)):
                regions.append((size, base))
            cursor = base+size
        pattern = struct.pack('<Q', self.base+DATAMODEL_INSTANCE_VTABLE_RVA)
        started = time.monotonic(); examined = 0
        found = set(self.worlds)
        for size, base, offset in scan_chunks(regions, self.scan_after):
            if time.monotonic()-started > 20 or examined > 4*1024**3:
                break
            data = self.read(base+offset, min(1048576, size-offset)); examined += len(data)
            self.scan_after = [size, base, offset]
            position = data.find(pattern)
            while position >= 0:
                candidate = base+offset+position
                if candidate%8 == 0 and self.kind(candidate) == '.?AVDataModel@RBX@@':
                    names = {self.name(c) for c in self.children(candidate)}
                    if {'Workspace', 'Players'} <= names:
                        found.add(candidate)
                position = data.find(pattern, position+8)
        self.worlds = sorted(found)
        if self.cache_path:
            publish(self.cache_path, {'pid': self.pid, 'created': self.created, 'build': BUILD_SHA256,
                                     'worlds': self.worlds, 'scan_after': self.scan_after})

    def snapshot(self, user_id, anchors, desired):
        matches = []
        for world in self.worlds:
            if self.ptr(world) != self.base+DATAMODEL_INSTANCE_VTABLE_RVA:
                continue
            services = {self.name(x): x for x in self.children(world)}
            try:
                workspace_id, scope = self.guid(services.get('Workspace', 0))
                players_id, _ = self.guid(services.get('Players', 0), scope)
                if (workspace_id, players_id) != (anchors['Workspace'], anchors['Players']):
                    continue
                for player in self.children(services['Players'], 128):
                    if self.read(player+824, 8) != struct.pack('<Q', user_id):
                        continue
                    if self.guid(player, scope)[0] != anchors['Player']:
                        continue
                    character = self.ptr(player+704)
                    if self.kind(character) != '.?AVModelInstance@RBX@@':
                        continue
                    matches.append((player, character, scope))
            except Unavailable:
                continue
        if len(matches) != 1:
            raise Unavailable('No unique character matching the authenticated account and three server anchors')
        player, character, scope = matches[0]
        character_id = self.guid(character, scope)[0]
        parts = {}; mounts = {}; accessories = {}; byid = {}; part_classes = {}; appearance = {}; observed_ids = {character_id};part_sockets={}
        for child in self.children(character, 256):
            if self.ptr(child+96) != character:
                raise Unavailable('Character changed during inspection')
            kind = self.kind(child)
            clothing_kind={'.?AVShirt@RBX@@':'Shirt','.?AVPants@RBX@@':'Pants','.?AVShirtGraphic@RBX@@':'ShirtGraphic',
                           '.?AVCharacterMesh@RBX@@':'CharacterMesh'}
            if kind in clothing_kind:
                identifier=self.guid(child,scope)[0]
                appearance.setdefault(clothing_kind[kind],[]).append(identifier);observed_ids.add(identifier)
                continue
            if kind == '.?AVModelInstance@RBX@@' and self.name(child)=='XmodzCosmeticBody':
                observed_ids.add(self.guid(child,scope)[0])
                for visual in self.children(child):
                    try:
                        observed_ids.add(self.guid(visual,scope)[0])
                        for node in self.children(visual):observed_ids.add(self.guid(node,scope)[0])
                    except Unavailable:continue
                continue
            if kind not in ('.?AVPart@RBX@@', '.?AVMeshPart@RBX@@', '.?AVAccessory@RBX@@'):
                continue
            identifier = self.guid(child, scope)[0]; byid[identifier] = child;observed_ids.add(identifier)
            if kind == '.?AVAccessory@RBX@@':
                instance_ids = {identifier}
                for handle in self.children(child, 128):
                    try:
                        instance_ids.add(self.guid(handle, scope)[0])
                        for node in self.children(handle, 128):
                            instance_ids.add(self.guid(node, scope)[0])
                    except Unavailable:
                        continue
                accessories[identifier] = {'name': self.name(child), 'pointer': child, 'instance_ids': instance_ids}
                continue
            name = self.name(child)
            if name in parts:
                raise Unavailable('Ambiguous character part')
            parts[name] = identifier
            part_classes[name]='MeshPart' if kind=='.?AVMeshPart@RBX@@' else 'Part'
            part_name=name;part_sockets[part_name]={}
            for attachment in self.children(child, 128):
                name = self.name(attachment)
                if self.kind(attachment)!='.?AVAttachment@RBX@@':
                    continue
                if self.ptr(attachment+96) != child or self.kind(attachment) != '.?AVAttachment@RBX@@':
                    raise Unavailable('Invalid socket parent or type')
                frame=frame_from_native(self.read(attachment+248,48))
                if name in part_sockets[part_name]:raise Unavailable('Ambiguous body socket')
                part_sockets[part_name][name]=frame
                if name not in desired:continue
                if name in mounts:
                    raise Unavailable('Ambiguous character socket')
                if part_name == 'HumanoidRootPart':
                    raise Unavailable('A root-relative socket cannot track limb animation')
                mounts[name] = {'instance_id': identifier, 'part_name': part_name,
                                'frame': frame}
        if set(mounts) != set(desired):
            raise Unavailable('Selected accessories have missing live limb sockets')
        if self.ptr(player+704) != character or self.guid(character, scope)[0] != character_id:
            raise Unavailable('Character respawned during inspection')
        return {'character_id': character_id, 'character': character, 'player': player, 'scope': scope,
                'parts': parts, 'mounts': mounts, 'accessories': accessories, 'byid': byid,
                'part_classes':part_classes,'appearance':appearance,'observed_ids':observed_ids,'part_sockets':part_sockets}

    def verify(self, snapshot, added):
        checks = []
        for accessory in added:
            ids = accessory['instance_ids']; obj = snapshot['accessories'].get(ids[0])
            if not obj:
                return False
            try:
                handle = next(x for x in self.children(obj['pointer']) if self.guid(x, snapshot['scope'])[0] == ids[1])
                weld = next(x for x in self.children(handle) if self.kind(x) == '.?AVWeld@RBX@@' and self.guid(x, snapshot['scope'])[0] == ids[3])
            except (StopIteration, Unavailable):
                return False
            mount = snapshot['mounts'][accessory['attachment']]
            checks.append(self.ptr(weld+272) == snapshot['byid'][mount['instance_id']])
        return all(checks) and self.ptr(snapshot['player']+704) == snapshot['character']


def socket_rows(snapshot):
    from build_game_skin_plan import cframe
    char_id = snapshot['character_id']; char_ref = reference(char_id)
    rows = [{'reference': char_ref, 'instance_id': char_id, 'class': 'Model', 'properties': []}]
    for name, identifier in snapshot['parts'].items():
        rows.append({'reference': reference(identifier), 'instance_id': identifier, 'class': 'Part',
                     'parent': char_ref, 'name': repr(name), 'properties': []})
    for name, mount in snapshot['mounts'].items():
        rows.append({'reference': f'runtime:{name}', 'class': 'Attachment', 'name': repr(name),
                     'parent': reference(mount['instance_id']),
                     'properties': [{'name': 'CFrame', 'encoded_hex': cframe(mount['frame']).hex()}]})
    return rows


def scan_chunks(regions, after=None):
    """Resume bounded scans so a large heap cannot be starved on every retry."""
    chunks=sorted((size,base,offset) for size,base in regions for offset in range(0,size,1048576))
    index=bisect.bisect_right(chunks,tuple(after)) if after else 0
    return chunks[index:]+chunks[:index]


def capture_socket_snapshot(pid, capture, root=None):
    """Bootstrap sockets from this capture, before a complete plan exists."""
    root = Path(root) if root else diagnostics_root()
    capture = Path(capture).resolve()
    if not capture.is_relative_to((root/'game-udp').resolve()):
        raise Unavailable('Capture outside the local session directory')
    marker = json.loads((capture/'game-session-marker.json').read_text())
    if not marker.get('replication_verified') or marker.get('player_pid') != pid:
        raise Unavailable('Capture does not belong to this verified player connection')
    rows = json.loads((capture/'instances-candidates.json').read_text())
    report = json.loads((capture/'replication-report.json').read_text())
    anchors = {}
    for name in ('Workspace', 'Players'):
        ids = {r['instance_id'] for r in rows if r['class'] == name}
        if len(ids) != 1:
            raise Unavailable('Ambiguous captured service anchor')
        anchors[name] = ids.pop()
    anchors['Player'] = int(report['own_player_reference'].split('0x')[1], 16)
    uid = int(json.loads((root/'local-inventory.json').read_text())['activeUserId'])
    reader = NativeReader(pid, root/'live-accessory-reader-cache.json')
    try:
        try:
            snapshot = reader.snapshot(uid, anchors, set())
        except Unavailable:
            reader.discover_worlds()
            snapshot = reader.snapshot(uid, anchors, set())
        if reference(snapshot['character_id']) != report['own_character_reference']:
            raise Unavailable('Captured character has respawned; waiting for its current graph')
        return snapshot
    finally:
        reader.close()


def merge_native_parts(rows, root_ref, snapshot):
    """Fill omitted limb rows without replacing authoritative wire instances."""
    if reference(snapshot['character_id']) != root_ref:
        raise Unavailable('Native sockets belong to a different character generation')
    result = list(rows)
    for name, identifier in snapshot['parts'].items():
        ref = reference(identifier)
        matches = [r for r in rows if r.get('reference') == ref or
                   (r.get('parent') == root_ref and r.get('class') in ('Part', 'MeshPart')
                    and str(r.get('name', '')).strip("'\"") == name)]
        if matches:
            if len(matches) != 1 or (matches[0].get('reference'), matches[0].get('parent'),
                    matches[0].get('class'), str(matches[0].get('name', '')).strip("'\"")) != (
                    ref, root_ref, snapshot['part_classes'][name], name):
                raise Unavailable('Captured and native character parts disagree')
            continue
        result.append({'reference': ref, 'instance_id': identifier,
                       'class': snapshot['part_classes'][name], 'parent': root_ref,
                       'name': repr(name), 'properties': []})
    return result


DETAIL_REVISION=2


def compile_details(avatar, model_root, snapshot):
    """Resolve selected body/head geometry and clothes before changing a plan."""
    from body_assets import BODY_TYPES, asset_type, describe
    from body_0749 import _scales_for_rig, _part_scale_factors, _scale_cframe,_cf_matrix
    import numpy as np
    from build_game_skin_plan import CLASSIC_CLOTHING, clothing_template
    scales=_scales_for_rig(avatar);parts=[];clothing=[];unsupported=[];sockets={};r6=[]
    rig='R6' if 'Torso' in snapshot['parts'] else 'R15'
    for asset in avatar.get('assets',[]):
        kind=asset_type(asset);path=Path(model_root)/f'{asset["id"]}.rbxm'
        if kind in CLASSIC_CLOTHING:
            cls,source,target=CLASSIC_CLOTHING[kind]
            clothing.append({'asset_id':asset['id'],'class':cls,'property':target,
                             'template':clothing_template(path,cls,source)})
        elif kind in BODY_TYPES:
            try:
                manifest=describe(path,kind,'R15' if kind in (17,79) else rig,allow_empty_r6=True)
                if rig=='R6' and kind not in (17,79):
                    if manifest.get('character_mesh'):r6.append({'asset_id':asset['id'],**manifest['character_mesh']})
                    continue
                entries=manifest['parts']
                if any(e['name'] not in snapshot['parts'] for e in entries):
                    raise Unavailable('Selected body requires limbs absent from this game rig')
                if any('Bone' in e.get('child_classes',[]) for e in entries):
                    raise Unavailable('Skinned body requires a validated bone hierarchy')
                asset_parts=[];asset_sockets={}
                for entry in entries:
                    factors=_part_scale_factors(entry['name'],scales)
                    selected_frames={name:_scale_cframe(frame,factors) for name,frame in entry['attachments'].items()}
                    native_frames=snapshot.get('part_sockets',{}).get(entry['name'],{})
                    anchor=entry.get('primary_anchor')
                    if anchor not in native_frames:
                        anchor=next((name for name in ('FaceCenterAttachment','HatAttachment','HairAttachment')
                                     if entry['name']=='Head' and name in native_frames and name in selected_frames),None)
                    if not anchor or anchor not in selected_frames:raise Unavailable('Body has no verified alignment socket')
                    matrix=_cf_matrix(native_frames[anchor])@np.linalg.inv(_cf_matrix(selected_frames[anchor]))
                    def frame_of(value):return {'position':value[:3,3].tolist(),'rotation':value[:3,:3].reshape(-1).tolist()}
                    asset_parts.append({'asset_id':asset['id'],'entry':entry,'factors':factors,'alignment':frame_of(matrix)})
                    asset_sockets[entry['name']]={name:frame_of(matrix@_cf_matrix(frame)) for name,frame in selected_frames.items()}
                parts.extend(asset_parts);sockets.update(asset_sockets)
            except (ValueError,KeyError) as error:
                unsupported.append({'asset_id':asset['id'],'reason':str(error)})
    signature=hashlib.sha256(json.dumps({'revision':DETAIL_REVISION,'avatar':avatar,'rig':rig,
                                       'alignments':[p['alignment'] for p in parts],'sockets':sockets},sort_keys=True).encode()).hexdigest()
    return {'signature':signature,'parts':parts,'clothing':clothing,'r6':r6,'sockets':sockets,'unsupported':unsupported}


def detail_records(previous, snapshot, avatar, schema, details, next_id):
    """Cosmetic geometry follows actual limbs; server animation joints stay intact."""
    from body_0749 import _part_visual_records, IDENTITY_CF
    from avatar_model import rgb_colors
    from build_game_skin_plan import make_instance,make_prop_update,make_delete_instance
    prior=(previous.get('runtime_details') or {}) if previous.get('character_reference')==reference(snapshot['character_id']) else {}
    observed=snapshot.get('observed_ids',set())
    if (prior.get('signature')==details['signature'] and prior.get('instance_ids') and
        set(prior['instance_ids'])<=observed):
        return [],prior,next_id
    groups=[];ids=[];items=[];model_id=None
    def alloc():
        nonlocal next_id
        result=next_id;next_id+=1;ids.append(result);return result
    root=snapshot['character_id'];colors=rgb_colors(avatar)
    old_model=prior.get('model_id')
    if old_model in observed:groups.append(make_delete_instance(old_model))
    for old in prior.get('clothing',[]):
        if old['instance_id'] in observed:groups.append(make_delete_instance(old['instance_id']))
    if details['parts']:
        model_id=alloc()
        groups.append(make_instance(schema,'Model',model_id,root,{'Name':'XmodzCosmeticBody','Archivable':True,
                                    'numExpectedDirectChildren':len(details['parts'])},new_tag=0xe1,protocol='ea'))
        for selected in details['parts']:
            entry=selected['entry'];name=entry['name'];identifier=snapshot['parts'][name]
            cls=snapshot.get('part_classes',{}).get(name,'Part')
            server={'reference':reference(identifier),'properties':[{'name':'CFrame','value':IDENTITY_CF}]}
            def aligned_instance(wire_schema,kind,identifier,parent,props,**kwargs):
                if kind=='Weld':props={**props,'C0':selected['alignment']}
                return make_instance(wire_schema,kind,identifier,parent,props,**kwargs)
            records,meta=_part_visual_records(aligned_instance,schema,entry,selected['asset_id'],model_id,
                                              server,selected['factors'],colors,alloc)
            # Appearance and Weld are atomic with hiding the original limb.
            records.extend([make_prop_update(schema,identifier,cls,'Transparency',1.0,prop_tag=0xe7),
                            make_prop_update(schema,identifier,cls,'CastShadow',False,prop_tag=0xe7)])
            groups.append(b''.join(records));items.append(meta)
    if details['r6']:
        groups.extend(make_delete_instance(i) for i in snapshot.get('appearance',{}).get('CharacterMesh',[]))
    for mesh in details['r6']:
        props={k:v for k,v in mesh.items() if k!='asset_id'}
        identifier=alloc();props.update(Name='XmodzBody',SourceAssetId=mesh['asset_id'])
        groups.append(make_instance(schema,'CharacterMesh',identifier,root,props,new_tag=0xe1,protocol='ea'))
        items.append({'asset_id':mesh['asset_id'],'instance_id':identifier,'kind':'CharacterMesh'})
    clothes=[]
    for garment in details['clothing']:
        records=[make_delete_instance(i) for i in snapshot.get('appearance',{}).get(garment['class'],[])
                 if i not in {c['instance_id'] for c in prior.get('clothing',[])}]
        identifier=alloc()
        records.append(make_instance(schema,garment['class'],identifier,root,
                                     {'Name':garment['class'],garment['property']:garment['template']},new_tag=0xe1,protocol='ea'))
        groups.append(b''.join(records));clothes.append({**garment,'instance_id':identifier})
    # Restore original native parts when a previously replaced slot is removed.
    replaced={p['entry']['name'] for p in details['parts']}
    for old in prior.get('items',[]):
        name=old.get('server_part')
        if name and name not in replaced and name in snapshot['parts']:
            cls=snapshot.get('part_classes',{}).get(name,'Part')
            groups.append(make_prop_update(schema,snapshot['parts'][name],cls,'Transparency',0.0,prop_tag=0xe7)+
                          make_prop_update(schema,snapshot['parts'][name],cls,'CastShadow',True,prop_tag=0xe7))
    for name,identifier in snapshot['parts'].items():
        if name=='HumanoidRootPart':continue
        key='headColor' if name=='Head' else 'torsoColor' if 'Torso' in name else ('left' if name.startswith('Left') else 'right')+('ArmColor' if any(x in name for x in ('Arm','Hand')) else 'LegColor')
        if key not in colors:continue
        rgb=[int(colors[key][i:i+2],16) for i in (0,2,4)]
        cls=snapshot.get('part_classes',{}).get(name,'Part')
        groups.append(make_prop_update(schema,identifier,cls,'Color3uint8',rgb,prop_tag=0xe7))
    return groups,{'signature':details['signature'],'instance_ids':ids,'model_id':model_id,
                   'items':items,'clothing':clothes,'unsupported':details['unsupported']},next_id


def make_mount_plan(previous, snapshot, avatar, assets, schema, capture_rows, baseline_names, asset_names, details=None):
    from build_game_skin_plan import (RecordPayload, _append_physical_accessories, batch_records,
                                      make_delete_instance, make_prop_update)
    snapshot=copy.deepcopy(snapshot)
    if details:
        for name,mount in snapshot['mounts'].items():
            frame=details['sockets'].get(mount['part_name'],{}).get(name)
            if frame:mount['frame']=frame
    char_id = snapshot['character_id']; char_ref = reference(char_id)
    prior = previous.get('added_accessories', []) if previous.get('character_reference') == char_ref else []
    present = {a['asset_id']: a for a in prior
               if set(a['instance_ids']) <= snapshot['accessories'].get(a['instance_ids'][0], {}).get('instance_ids', set())}
    if details and (previous.get('detail_revision')!=DETAIL_REVISION or
                    (previous.get('runtime_details') or {}).get('signature')!=details['signature']):
        # Recreate once when head scale or appearance changes, so Handle tint,
        # mesh scale and C0 also refresh alongside the limb socket.
        present={}
    identifiers = {r['instance_id'] for r in capture_rows if 'instance_id' in r}
    identifiers.update(snapshot['byid']); identifiers.add(char_id)
    identifiers.update(i for a in previous.get('added_accessories', []) for i in a['instance_ids'])
    identifiers.update((previous.get('runtime_details') or {}).get('instance_ids',[]))
    payload = RecordPayload(b'\xea'); added = []; groups = []
    for identifier, native in snapshot['accessories'].items():
        if native['name'] in baseline_names and native['name'] not in asset_names.values():
            groups.append(make_delete_instance(identifier))
    selected = {a['id'] for a in assets}
    for accessory in prior:
        if accessory['instance_ids'][0] in snapshot['accessories'] and (accessory['asset_id'] not in present or accessory['asset_id'] not in selected):
            groups.append(make_delete_instance(accessory['instance_ids'][0]))
    next_id = max(identifiers)+1_000_000
    if next_id >= 0x70000000:
        raise Unavailable('Receive-side instance ID allocation exhausted')
    runtime_details=None
    if details:
        extra,runtime_details,next_id=detail_records(previous,snapshot,avatar,schema,details,next_id)
        groups.extend(extra)
    for asset in assets:
        existing = present.get(asset['id'])
        if existing:
            mount = snapshot['mounts'][existing['attachment']]
            groups.append(make_prop_update(schema, existing['instance_ids'][3], 'Weld', 'Part1', mount['instance_id'], prop_tag=0xe7) +
                          make_prop_update(schema, existing['instance_ids'][3], 'Weld', 'C1', mount['frame'], prop_tag=0xe7))
            added.append(existing)
        else:
            before = len(payload.records)
            next_id, new = _append_physical_accessories(schema, socket_rows(snapshot), char_ref, char_id,
                                                       avatar, [asset], {}, identifiers, next_id, 0xe1, 'ea', payload)
            added.extend(new)
            # One atomic accessory group per datagram budget: no split Handle/Weld.
            groups.append(b''.join(payload.records[before:]))
    for accessory in added:
        mount = snapshot['mounts'][accessory['attachment']]
        accessory.update(mount_mode='runtime_limb_socket', mount_part_name=mount['part_name'],
                         mount_reference=reference(mount['instance_id']))
    batches = batch_records(groups, envelope=b'\xea')
    return {**previous, 'character_reference': char_ref, 'added_accessories': added,
            'payload_hex': batches[0].hex(), 'payloads_hex': [b.hex() for b in batches],
            'payload_bytes': sum(map(len, batches)), 'execution_scope': 'live_runtime_accessory_mounts',
            'added_body_parts': [], 'replaced_body_parts': [], 'added_clothing': [], 'removed_clothing': [],
            'updated_body_colors': [], 'updated_animations': [], 'added_emotes': [], 'emote_update_count': 0,
            'preparation_armed_monotonic': time.monotonic(), 'repair_kind': 'live_body_limb_welds',
            'full_outfit_verified': False, 'runtime_scope_verified': True,
            'runtime_details':runtime_details,
            'detail_revision':DETAIL_REVISION,
            'created_instances': sum(len(a['instance_ids']) for a in added if a['asset_id'] not in present)}


def monitor(player_pid, stop, root=None):
    """Watch respawns; native Welds themselves handle every animation frame."""
    from avatar_model import canonical
    from build_game_skin_plan import ACCESSORY_TYPES
    from decode_game_instances import DecoderState
    from read_avatar_model import read_model
    root = Path(root) if root else diagnostics_root()
    reader = None; prepared = None; last_attempt = {}; attempts = {}; last_state = None; detail_cache=None
    def status(phase, **extra):
        nonlocal last_state
        state = (phase, extra)
        if state != last_state:
            publish(root/'live-accessory-status.json', {'phase': phase, 'memory_written': False,
                    'player_pid': player_pid, 'observed_monotonic': time.monotonic(), **extra})
            last_state = state
    try:
        while not stop.wait(.5):
            try:
                plan_path = root/'game-skin-plan.json'; plan = json.loads(plan_path.read_text())
                if (not plan.get('enabled') or plan.get('unsupported_selected_assets') or plan.get('deferred_model_assets') or
                    plan.get('replication_protocol') != 'ea_lz4' or str(plan.get('execution_scope','')).startswith('offline')):
                    continue
                cap = Path(plan['source_capture']).resolve()
                if not cap.is_relative_to((root/'game-udp').resolve()):
                    raise Unavailable('Capture outside the local session directory')
                marker = json.loads((cap/'game-session-marker.json').read_text())
                if not marker.get('replication_verified') or marker.get('player_pid') != player_pid or marker['peer'] != plan['peer']:
                    raise Unavailable('Capture does not belong to this verified player connection')
                saved = json.loads((root/'local-inventory.json').read_text()); uid = int(saved['activeUserId'])
                avatar = canonical(saved['localAvatars'][str(uid)])
                signature = (plan['client_random'], uid, json.dumps(avatar, sort_keys=True))
                if not prepared or prepared[0] != signature:
                    assets = [a for a in avatar['assets'] if a['assetType']['id'] in ACCESSORY_TYPES]
                    desired = set(); asset_names = {}
                    for asset in assets:
                        model = read_model(root/f'avatar-models/{asset["id"]}.rbxm')
                        if any(x['class'] == 'WrapLayer' for x in model):
                            raise Unavailable('Layered accessory deformation requires a separate validated path')
                        handle = next(x for x in model if x['class'] in ('Part', 'MeshPart') and x['properties'].get('Name') == 'Handle')
                        desired.add(next(x['properties']['Name'] for x in model if x['class'] == 'Attachment' and x.get('parent') == handle['id']))
                        asset_names[asset['id']] = next(x['properties']['Name'] for x in model if x['class'] == 'Accessory')
                    rows = json.loads((cap/'instances-candidates.json').read_text())
                    own = json.loads((cap/'own-character-candidates.json').read_text())
                    report = json.loads((cap/'replication-report.json').read_text())
                    anchors = {name: next(r['instance_id'] for r in rows if r['class'] == name) for name in ('Workspace', 'Players')}
                    anchors['Player'] = int(report['own_player_reference'].split('0x')[1], 16)
                    state = DecoderState(); state.load_schema(cap/'network-schema.json')
                    baseline = {r.get('name', '').strip("'\"") for r in own if r['class'] == 'Accessory'}
                    prepared = (signature, assets, desired, asset_names, rows, anchors, state.schema, baseline)
                _, assets, desired, names, rows, anchors, schema, baseline = prepared
                if reader is None:
                    reader = NativeReader(player_pid, root/'live-accessory-reader-cache.json')
                try:
                    snap = reader.snapshot(uid, anchors, desired)
                except Unavailable:
                    reader.discover_worlds()
                    snap = reader.snapshot(uid, anchors, desired)
                key = (signature, snap['character_id'])
                detail_key=(signature,tuple(sorted(snap['parts'])),json.dumps(snap.get('part_sockets',{}),sort_keys=True))
                if detail_cache is None or detail_cache[0]!=detail_key:
                    detail_cache=(detail_key,compile_details(avatar,root/'avatar-models',snap))
                details=detail_cache[1]
                selected = {a['id'] for a in assets}
                added = plan.get('added_accessories', [])
                observed_details=plan.get('runtime_details') or {}
                details_ready=(plan.get('detail_revision')==DETAIL_REVISION and
                               observed_details.get('signature')==details['signature'] and
                               set(observed_details.get('instance_ids',[]))<=snap.get('observed_ids',set()))
                if (plan.get('character_reference') == reference(snap['character_id']) and
                    {a['asset_id'] for a in added} == selected and reader.verify(snap, added) and details_ready):
                    # Persist a seed only after this exact creation/repair has
                    # been accepted natively. Sent status alone is insufficient.
                    try:
                        sent = json.loads((root/'game-skin-status.json').read_text())
                        if (sent.get('phase') == 'sent' and isinstance(sent.get('packet_number'), int) and
                            sent.get('observed_monotonic', 0) >= plan.get('preparation_armed_monotonic', float('inf')) and
                            sent.get('sent_batches') == sent.get('batch_count') == len(plan['payloads_hex'])):
                            fingerprint = hashlib.sha256(bytes.fromhex(plan['client_random'])).hexdigest()
                            observation = {'session': fingerprint, 'packet_number': sent['packet_number'],
                                           'observed_monotonic': sent['observed_monotonic']}
                            old = json.loads((root/'live-accessory-counter.json').read_text()) if (root/'live-accessory-counter.json').exists() else {}
                            if old.get('packet_number') != observation['packet_number'] or old.get('session') != fingerprint:
                                age = observation['observed_monotonic']-old.get('observed_monotonic', observation['observed_monotonic'])
                                rate = (observation['packet_number']-old.get('packet_number', observation['packet_number']))/age if age>5 and old.get('session')==fingerprint else 40
                                observation['estimated_rate'] = min(1000, max(0, rate))
                                publish(root/'live-accessory-counter.json', observation)
                    except (OSError, ValueError, KeyError):
                        pass
                    status('verified_limb_welds', character_reference=reference(snap['character_id']), accessory_count=len(added),
                           detail_instances=len(observed_details.get('instance_ids',[])),unsupported_details=details['unsupported'],
                           full_outfit_visually_verified=False)
                    continue
                # Allow all batches to arrive before considering a repair. Never
                # republish creation records for an already observed Accessory.
                if time.monotonic()-last_attempt.get(key, -100) < 15:
                    continue
                if attempts.get(key, 0) >= 3:
                    status('awaiting_native_acceptance', character_reference=reference(snap['character_id']))
                    continue
                updated = make_mount_plan(plan, snap, avatar, assets, schema, rows, baseline, names,details)
                if reader.ptr(snap['player']+704) != snap['character']:
                    raise Unavailable('Character changed before publication')
                latest = json.loads(plan_path.read_text())
                if latest.get('client_random') != plan['client_random'] or latest.get('payloads_hex') != plan.get('payloads_hex'):
                    raise Unavailable('Appearance plan changed before publication')
                # A restarted relay can use a bounded-rate estimate seeded only
                # by a natively verified appearance in this same connection.
                try:
                    observed = json.loads((root/'live-accessory-counter.json').read_text())
                    if observed.get('session') == hashlib.sha256(bytes.fromhex(plan['client_random'])).hexdigest():
                        age = max(0, time.monotonic()-observed['observed_monotonic'])
                        seed = observed['packet_number']+1+int(age*observed.get('estimated_rate', 40))
                        updated['expected_packet_numbers'] = {**plan['expected_packet_numbers'], 'False': seed}
                except (OSError, ValueError, KeyError):
                    pass
                publish(plan_path, updated)
                last_attempt[key] = time.monotonic()
                attempts[key] = attempts.get(key,0)+1
                status('armed_limb_welds', character_reference=reference(snap['character_id']), accessory_count=len(updated['added_accessories']))
            except (Unavailable, OSError, ValueError, KeyError, StopIteration, psutil.Error) as error:
                status('waiting_for_validated_sockets', reason=str(error)[:200])
                stop.wait(1)
    finally:
        if reader:
            reader.close()


def start_monitor(player_pid):
    stop = threading.Event()
    worker = threading.Thread(target=monitor, args=(player_pid, stop), daemon=True, name='live-accessory-sockets')
    worker.start()
    return stop, worker


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('player_pid', type=int)
    args = parser.parse_args()
    monitor(args.player_pid, threading.Event())
