"""Experimental receive-only accessory packet rewrite for a verified local session."""
import hashlib
import json
import time
from pathlib import Path
import lz4.block
from aioquic.buffer import Buffer
from aioquic.quic.crypto import CryptoPair
from aioquic.quic.packet import pull_ack_frame
from aioquic.tls import CipherSuite

ROOT=Path(__file__).resolve().parent



from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
def vint(value):
    for size,limit,flag in ((1,64,0),(2,16384,0x4000),(4,1073741824,0x80000000),(8,1<<62,0xc000000000000000)):
        if value<limit:return (value|flag).to_bytes(size,'big')
    raise ValueError('QUIC varint outside range')


def frames(payload):
    buf=Buffer(data=payload)
    while not buf.eof():
        start=buf.tell(); kind=buf.pull_uint_var(); data=None
        if kind in (0,1,0x1e):pass
        elif kind in (2,3):
            pull_ack_frame(buf)
            if kind==3:
                for _ in range(3):buf.pull_uint_var()
        elif kind==4:
            for _ in range(3):buf.pull_uint_var()
        elif kind in (5,0x11,0x15):
            for _ in range(2):buf.pull_uint_var()
        elif kind==6:
            buf.pull_uint_var();buf.pull_bytes(buf.pull_uint_var())
        elif kind==7:buf.pull_bytes(buf.pull_uint_var())
        elif 8<=kind<=15:
            buf.pull_uint_var()
            if kind&4:buf.pull_uint_var()
            length=buf.pull_uint_var() if kind&2 else buf.capacity-buf.tell()
            buf.pull_bytes(length)
        elif kind in (0x10,0x12,0x13,0x14,0x16,0x17,0x19):buf.pull_uint_var()
        elif kind==0x18:
            buf.pull_uint_var();buf.pull_uint_var();buf.pull_bytes(buf.pull_uint8()+16)
        elif kind in (0x1a,0x1b):buf.pull_bytes(8)
        elif kind in (0x1c,0x1d):
            buf.pull_uint_var()
            if kind==0x1c:buf.pull_uint_var()
            buf.pull_bytes(buf.pull_uint_var())
        elif kind in (0x30,0x31):
            length=buf.pull_uint_var() if kind==0x31 else buf.capacity-buf.tell()
            data=buf.pull_bytes(length)
        else:raise ValueError(f'Unsupported QUIC frame {kind:#x}')
        yield start,buf.tell(),kind,data


def _read_varuint(data,pos=0):
    value=shift=0
    while True:
        byte=data[pos];pos+=1
        value|=(byte&0x7f)<<shift
        if not (byte&0x80):return value,pos
        shift+=7


def _encode_varuint(value):
    out=bytearray()
    while value>=128:out.append((value&127)|128);value>>=7
    out.append(value)
    return bytes(out)


def append_accessories(plaintext,accessories,flow_id=5,max_growth=1400):
    if accessories[:1] not in (b'\xc3',b'\xea') or accessories[-1:]!=b'\0':
        raise ValueError('Invalid accessory message envelope')
    expected_tag=accessories[:1]
    for start,end,kind,data in frames(plaintext):
        if data is None:continue
        inner=Buffer(data=data)
        flow,sequence=inner.pull_uint_var(),inner.pull_uint_var()
        flags=inner.pull_uint8()
        position=inner.tell(); app=data[position:]
        if flow!=flow_id or flags:continue
        if app[:1]==b'\xa9' and expected_tag==b'\xea' and len(app)>2:
            try:
                usize,hdr_end=_read_varuint(app,1)
                if not 0<usize<=65536:continue
                decompressed=lz4.block.decompress(app[hdr_end:],uncompressed_size=usize)
            except Exception:continue
            if decompressed[:1]!=b'\xea' or decompressed[-1:]!=b'\0':continue
            combined=decompressed[:-1]+accessories[1:]
            compressed=lz4.block.compress(combined,store_size=False)
            wrapped=b'\xa9'+_encode_varuint(len(combined))+compressed
            replacement=data[:position]+wrapped
        elif app[:1]==expected_tag and app[-1:]==b'\0':
            replacement=data[:position]+app[:-1]+accessories[1:]
        else:continue
        frame=b'\x31'+vint(len(replacement))+replacement
        updated=plaintext[:start]+frame+plaintext[end:]
        if len(updated)-len(plaintext)>max_growth:continue
        # Verify the complete transport framing remains readable.
        list(frames(updated))
        return updated
    return None


class GameSkinRelay:
    def __init__(self):
        self.path=_data_root()/'game-skin-plan.json'
        self.mtime=None;self.plan=None;self.contexts={};self.expected={};self.sent=False;self.synced=False;self.identity=None
        self.payloads=[];self.batch_index=0
        self.transport_identity=None
        self.counter_search={};self.counter_misses=0;self.last_transport_status=0

    def transport_status(self,phase,**extra):
        now=time.monotonic()
        if now-self.last_transport_status<2:return
        self.last_transport_status=now
        (_data_root()/'game-skin-transport-status.json').write_text(json.dumps({
            'phase':phase,'observed_monotonic':now,'target_peer':self.plan.get('peer'),
            'receive_only':True,**extra},indent=2))

    def status(self,phase,**extra):
        now=time.monotonic()
        armed=(self.plan or {}).get('preparation_armed_monotonic')
        (_data_root()/'game-skin-status.json').write_text(json.dumps({
            'phase':phase,'experimental':True,'receive_only':True,'sent':self.sent,
            'appearance_verified':False,
            'client_random_fingerprint':hashlib.sha256(bytes.fromhex(self.plan['client_random'])).hexdigest()
                if self.plan and self.plan.get('client_random') else None,
            'observed_monotonic':now,
            'seconds_since_plan_armed':round(max(0,now-armed),6) if isinstance(armed,(int,float)) else None,
            'first_visible_frame_measured':False,**extra},indent=2))

    def load(self):
        try:mtime=self.path.stat().st_mtime_ns
        except FileNotFoundError:return False
        if mtime==self.mtime:return bool(self.plan and self.plan.get('enabled'))
        plan=json.loads(self.path.read_text())
        if plan.get('execution_scope') == 'offline_current_layout_inspection':
            self.mtime=mtime;self.plan=None;self.contexts={};self.payloads=[];self.expected={}
            self.sent=False;self.synced=False;self.identity=None;self.batch_index=0
            self.status('offline_inspection_blocked',appearance_verified=False,
                reason='Unverified replication candidates cannot be loaded as a live appearance plan')
            return False
        if plan.get('execution_scope') in ('offline_body_preview','offline_full_avatar_graph') or plan.get('added_body_parts') or plan.get('body_preview'):
            self.mtime=mtime;self.plan=None;self.contexts={};self.payloads=[];self.sent=False;self.synced=False;self.identity=None
            self.status('body_preview_blocked',appearance_verified=False,
                reason='Offline body plans cannot be sent; native validation and explicit approval are required')
            return False
        if not plan.get('enabled'):
            self.mtime=mtime;self.plan=None;self.contexts={};self.payloads=[];self.identity=None
            self.expected={};self.sent=False;self.synced=False;self.batch_index=0
            self.status('disabled',reason=plan.get('reason','plan_disabled'))
            return False
        if plan.get('unsupported_selected_assets') or plan.get('deferred_model_assets'):
            self.mtime=mtime;self.plan=None;self.contexts={};self.payloads=[];self.expected={}
            self.sent=False;self.synced=False;self.identity=None;self.batch_index=0
            self.status('incomplete_appearance_blocked',appearance_verified=False,
                unsupported_asset_count=len(plan.get('unsupported_selected_assets',[])),
                deferred_model_count=len(plan.get('deferred_model_assets',[])),
                reason='The selected outfit is incomplete; a partial plan cannot be applied')
            return False
        raw_payloads=plan.get('payloads_hex')
        if raw_payloads is None:
            raw_payloads=[plan['payload_hex']]
        if not isinstance(raw_payloads,list) or not raw_payloads:
            raise ValueError('Appearance plan has no payloads')
        payloads=[bytes.fromhex(value) for value in raw_payloads]
        identity=(plan['client_random'],hashlib.sha256(b''.join(payloads)).hexdigest(),
                  tuple(plan.get('peer',())),str(plan['keys_file']),
                  plan.get('cipher_suite','AES_256_GCM_SHA384'),int(plan.get('server_cid_length',20)))
        if identity==self.identity:
            self.mtime=mtime;self.plan=plan;return True
        keyfile=Path(plan['keys_file']).resolve()
        if not keyfile.is_relative_to((_data_root()/'game-udp').resolve()):raise ValueError('Session key path outside diagnostic captures')
        keytext=keyfile.read_text()
        transport_identity=(plan['client_random'],str(keyfile),hashlib.sha256(keytext.encode()).hexdigest(),
                            tuple(plan.get('peer',())),plan.get('cipher_suite','AES_256_GCM_SHA384'),
                            int(plan.get('server_cid_length',20)))
        continuing=transport_identity==self.transport_identity and False in self.contexts
        contexts={}
        suite=CipherSuite[plan.get('cipher_suite','AES_256_GCM_SHA384')]
        for line in keytext.splitlines():
            label,random,secret=line.split()
            if random!=plan['client_random']:continue
            if label not in ('CLIENT_TRAFFIC_SECRET_0','SERVER_TRAFFIC_SECRET_0'):continue
            client=label.startswith('CLIENT')
            pair=CryptoPair()
            # Both contexts are set so aioquic can advance key phases safely.
            for context in (pair.recv,pair.send):context.setup(cipher_suite=suite,secret=bytes.fromhex(secret),version=1)
            contexts[client]=pair
        if False not in contexts:raise ValueError('Verified server traffic secret is required')
        if not continuing:
            self.contexts=contexts;self.expected={key=='True':value for key,value in plan['expected_packet_numbers'].items()}
            self.synced=False
            self.counter_search={};self.counter_misses=0
        self.transport_identity=transport_identity
        self.identity=identity;self.plan=plan;self.sent=False;self.mtime=mtime
        self.payloads=payloads;self.batch_index=0
        self.status('armed',accessory_count=len(plan.get('added_accessories',[])),
                    clothing_count=len(plan.get('added_clothing',[])),
                    emote_count=len(plan.get('added_emotes',[])),batch_count=len(payloads))
        return True

    def process(self,flow,message):
        original=message.content
        try:
            if not self.load() or message.from_client:return original
            if tuple(flow.server_conn.address)!=tuple(self.plan['peer']):
                if not self.sent:self.transport_status('waiting_for_target_peer',observed_peer=flow.server_conn.address)
                return original
            if len(original)<4:return original
            offset=original[3] if original[:3]==b'\x01\0\0' else 0
            packet=original[offset:]
            if not packet or packet[0]&128 or not packet[0]&64:return original
            pair=self.contexts[False]
            cid_length=int(self.plan.get('server_cid_length',20))
            expected=self.expected.get(False,0)
            header,payload,pn=None,None,None
            # Counter seeds come from the authenticated capture. A short backlog
            # is covered when a diagnostic snapshot predates the live packet.
            plain_header,truncated=pair.recv.hp.remove(packet,1+cid_length)
            window=1<<(8*((plain_header[0]&3)+1))
            offsets=[0]
            # Search progressively across packets. Repeating 2,047 failed
            # decryptions on every datagram stalls the proxy and never reaches
            # a session more than 1,024 truncated-counter windows ahead.
            start=1 if self.synced else self.counter_search.get(window,1)
            limit=4 if self.synced else 17
            for step in range(start,start+limit-1):
                offsets.append(step*window)
                if step<=4 or not self.synced:offsets.append(-step*window)
            for delta in offsets:
                try:
                    header,payload,pn=pair.decrypt_packet(packet,1+cid_length,max(0,expected+delta))
                    break
                except Exception:continue
            if payload is None:
                self.counter_misses+=1
                if self.synced and self.counter_misses>=8:self.synced=False
                if not self.synced:self.counter_search[window]=start+limit-1
                self.transport_status('waiting_for_authenticated_counter',counter_window=window,
                                      searched_windows=self.counter_search.get(window,0))
                return original
            self.synced=True
            self.counter_misses=0;self.counter_search.clear()
            self.expected[False]=max(self.expected.get(False,0),pn+1)
            # Keep following the authenticated counter after the last batch.
            # A respawn repair must retain this connection's live epoch.
            if self.sent:return original
            addition=self.payloads[self.batch_index]
            updated=append_accessories(payload,addition,int(self.plan.get('datagram_flow_id',5)),
                                       1452-len(original))
            if updated is None:
                self.transport_status('waiting_for_replication_datagram',packet_authenticated=True,packet_bytes=len(original))
                return original
            encoded=pair.recv.encrypt_packet(header,updated,pn)
            if len(encoded)+offset>1452:return original
            # Re-decrypt with the same validated context before exposing bytes.
            _,check,check_pn,_=pair.recv.decrypt_packet(encoded,1+cid_length,pn)
            if check!=updated or check_pn!=pn:raise ValueError('Re-encryption verification failed')
            self.batch_index+=1;self.sent=self.batch_index==len(self.payloads)
            self.status('sent' if self.sent else 'sending',packet_number=pn,accessory_count=len(self.plan.get('added_accessories',[])),
                        clothing_count=len(self.plan.get('added_clothing',[])),
                        emote_count=len(self.plan.get('added_emotes',[])),
                        added_bytes=len(encoded)-len(packet),appearance_verified=False,
                        sent_batches=self.batch_index,batch_count=len(self.payloads))
            print(f'[LOCAL GAME SKINS] Sent receive-only appearance batch {self.batch_index}/{len(self.payloads)}; visual acceptance unverified',flush=True)
            return original[:offset]+encoded
        except Exception as error:
            self.status('error',error=type(error).__name__+': '+str(error)[:120])
            return original
