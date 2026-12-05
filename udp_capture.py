"""Bounded, passive collection of encrypted game datagrams, never handshake tickets."""
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def dominant_peer(metadata):
    """A synthetic envelope still contains genuine direct-QUIC traffic."""
    peers=Counter()
    for row in metadata:
        peer=row.get('peer')
        if (isinstance(peer,(list,tuple)) and len(peer)==2 and isinstance(peer[0],str)
                and type(peer[1]) is int and 0<peer[1]<65536):
            peers[tuple(peer)]+=1
    if not peers:raise ValueError('Waiting for a captured game peer')
    return peers.most_common(1)[0][0]


class GameCapture:
    def __init__(self, root, limit=64 * 1024 * 1024, packet_limit=50000,_session_only=False,_directory=None):
        self.base_root=Path(root)
        self.active_game=None
        self.sessions={}
        self.session_only=_session_only
        self.root = Path(_directory) if _directory else self.base_root / datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
        self.root.mkdir(parents=True, exist_ok=True)
        self.limit, self.packet_limit = limit, packet_limit
        self.size = self.count = 0
        self.shapes = Counter()
        self.disabled = False

    @staticmethod
    def matches(payload):
        return GameCapture.quic_offset(payload) is not None

    @staticmethod
    def quic_offset(payload):
        from aioquic.buffer import Buffer
        from aioquic.quic.packet import pull_quic_header
        offset = payload[3] if len(payload)>4 and payload[:3]==b'\x01\x00\x00' else 0
        if offset and (offset<4 or offset>len(payload)):
            return None
        body=payload[offset:]
        if len(body)<21 or not body[0]&0x40:
            return None
        if body[0]&0x80:
            try:
                header=pull_quic_header(Buffer(data=body))
                if header.version not in (1,0x6b3343cf):
                    return None
            except Exception:
                return None
        return offset

    def record(self, flow, message, process_id=None):
        # DNS transaction IDs can look like QUIC fixed bits. They are not game
        # captures and must retain the proxy's normal DNS handling.
        if flow.server_conn.address and flow.server_conn.address[1] in (53,5353):return
        payload = message.content
        offset=self.quic_offset(payload)
        flow_id=str(flow.client_conn.id)
        if not self.session_only and offset is not None and message.from_client and payload[offset]&0x80:
            from aioquic.buffer import Buffer
            from aioquic.quic.packet import pull_quic_header,QuicPacketType
            header=pull_quic_header(Buffer(data=payload[offset:]))
            if header.packet_type==QuicPacketType.INITIAL and flow_id not in self.sessions:
                directory=self.base_root/(datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')+'_'+flow_id[:8])
                child=GameCapture(self.base_root,self.limit,self.packet_limit,True,directory)
                self.sessions[flow_id]=child
                (child.root/'game-session-marker.json').write_text(json.dumps({'flow_id':flow_id,
                    'peer':flow.server_conn.address,'game_session':False,'replication_verified':False,
                    'player_pid':process_id if type(process_id) is int and process_id>0 else None,
                    'transport_envelope':'rupp' if offset else 'direct_quic'},indent=2))
                if len(self.sessions)>8:self.sessions.pop(next(iter(self.sessions)))
                print('[GAME CAPTURE] New QUIC candidate; game replication not verified',flush=True)
        if not self.session_only and flow_id in self.sessions:
            self.sessions[flow_id].record(flow,message,process_id=process_id)
            return
        if not self.session_only and self.sessions:
            return
        if self.disabled:return
        # Only retain length and a one-byte discriminator for unmatched traffic.
        shape = f'{payload[:1].hex()}:{len(payload)}'
        if len(self.shapes) < 256 or shape in self.shapes:
            self.shapes[shape] += 1
        if self.matches(payload):
            original_offset=self.quic_offset(payload)
            # Preserve the common file envelope for direct QUIC datagrams.
            if original_offset==0:
                payload=b'\x01\x00\x00\x04'+payload
            if self.count >= self.packet_limit or self.size + len(payload) * 2 > self.limit:
                self.disabled = True
                print('[GAME CAPTURE] Size limit reached; forwarding continues unchanged', flush=True)
            else:
                with (self.root / 'packets.hex').open('a', encoding='ascii') as output:
                    output.write(payload.hex() + '\n')
                with (self.root / 'metadata.jsonl').open('a', encoding='utf-8') as output:
                    output.write(json.dumps({'index': self.count, 'from_client': message.from_client,
                                             'peer': flow.server_conn.address,
                                             'player_pid':process_id if type(process_id) is int and process_id>0 else None,
                                             'synthetic_wrapper': original_offset==0,
                                             'timestamp': message.timestamp, 'length': len(payload)}) + '\n')
                self.count += 1
                self.size += len(payload) * 2
                if self.count == 1:
                    print('[GAME CAPTURE] First matching encrypted game datagram captured', flush=True)
        if self.count < 2 or sum(self.shapes.values()) % 100 == 0:
            (self.root / 'summary.json').write_text(json.dumps({
                'matched_packets': self.count, 'hex_bytes': self.size,
                'datagram_shapes': dict(self.shapes), 'limit_reached': self.disabled}, indent=2))
