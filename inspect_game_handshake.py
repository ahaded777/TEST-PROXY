"""Inspect public TLS negotiation in a recorded QUIC capture, without secrets.

Only QUIC Initial packets use public, connection-ID-derived keys. This tool
never opens key logs or decrypts game application traffic and never sends data.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from aioquic.buffer import Buffer
from aioquic.quic.crypto import CryptoPair
from aioquic.quic.packet import pull_quic_header,QuicPacketType
from aioquic.tls import CipherSuite,pull_client_hello,pull_server_hello

from decode_game_quic import crypto_frames
from udp_capture import dominant_peer,GameCapture


def reassemble(fragments):
    result=b''
    for offset,chunk in sorted(fragments):
        if type(offset)!=int or offset<0 or offset+len(chunk)>1024*1024:
            raise ValueError('Handshake exceeds bounded stream size')
        if offset>len(result):break
        overlap=min(len(result)-offset,len(chunk))
        if result[offset:offset+overlap]!=chunk[:overlap]:
            raise ValueError('Conflicting Initial handshake fragments')
        result+=chunk[overlap:]
    return result


def certificate_types(extensions):
    result={}
    for kind,value in extensions:
        if kind not in (19,20):continue
        if not value or value[0]!=len(value)-1:
            raise ValueError('Malformed offered certificate-type extension')
        result['client' if kind==19 else 'server']=[
            {0:'x509',2:'raw_public_key'}.get(number,f'unknown_{number}') for number in value[1:]]
    return result


def negotiation(client_bytes,server_bytes):
    result={'client_hello_complete':False,'server_hello_complete':False}
    def complete(data,kind):
        if len(data)<4:return False
        if data[0]!=kind:raise ValueError('Unexpected Initial TLS message type')
        return len(data)>=4+int.from_bytes(data[1:4],'big')
    if complete(client_bytes,1):
        hello=pull_client_hello(Buffer(data=client_bytes))
        result.update(client_hello_complete=True,application_protocols=hello.alpn_protocols or [],
            server_name_present=hello.server_name is not None,
            offered_cipher_suites=hello.cipher_suites,supported_versions=hello.supported_versions,
            supported_groups=hello.supported_groups,
            key_share_sizes=[{'group':group,'bytes':len(value)} for group,value in hello.key_share or []],
            offered_certificate_types=certificate_types(hello.other_extensions),
            other_extension_types=[kind for kind,_ in hello.other_extensions])
    if complete(server_bytes,2):
        hello=pull_server_hello(Buffer(data=server_bytes))
        try:name=CipherSuite(hello.cipher_suite).name
        except ValueError:name=f'unknown_{hello.cipher_suite}'
        result.update(server_hello_complete=True,selected_cipher_suite=name,
            selected_version=hello.supported_version,
            selected_key_share_group=hello.key_share[0] if hello.key_share else None)
    return result


def inspect(capture):
    capture=Path(capture)
    packets=(capture/'packets.hex').read_text().splitlines()
    metadata=[json.loads(line) for line in (capture/'metadata.jsonl').read_text().splitlines()]
    peer=dominant_peer(metadata);pairs={};expected={True:0,False:0}
    fragments={True:[],False:[]};counts=Counter();versions=set()
    for line,meta in zip(packets,metadata):
        if tuple(meta.get('peer',()))!=peer:continue
        raw=bytes.fromhex(line);offset=GameCapture.quic_offset(raw)
        if offset is None:continue
        datagram=raw[offset:];position=0;client=meta.get('from_client')
        if type(client)!=bool:raise ValueError('Invalid packet direction')
        while position<len(datagram) and datagram[position]&128:
            remaining=datagram[position:]
            buf=Buffer(data=remaining);header=pull_quic_header(buf)
            if not 0<header.packet_length<=len(remaining):raise ValueError('Invalid coalesced packet length')
            packet=remaining[:header.packet_length];position+=header.packet_length
            versions.add(header.version)
            if header.packet_type==QuicPacketType.RETRY:
                # The next Initial uses the Retry's source CID to derive keys.
                pairs={direction:CryptoPair() for direction in (True,False)}
                for direction,pair in pairs.items():
                    pair.setup_initial(cid=header.source_cid,is_client=not direction,version=header.version)
                expected={True:0,False:0};fragments={True:[],False:[]};counts['retry']+=1
                continue
            if header.packet_type!=QuicPacketType.INITIAL:continue
            if client and not pairs:
                pairs={direction:CryptoPair() for direction in (True,False)}
                for direction,pair in pairs.items():
                    pair.setup_initial(cid=header.destination_cid,is_client=not direction,version=header.version)
            if client not in pairs:continue
            try:
                _,payload,pn=pairs[client].decrypt_packet(packet,buf.tell(),expected[client])
            except Exception:
                counts['initial_authentication_failed']+=1;continue
            expected[client]=max(expected[client],pn+1)
            counts['authenticated_initial_packets']+=1
            fragments[client].extend(crypto_frames(payload))
    result=negotiation(reassemble(fragments[True]),reassemble(fragments[False]))
    return {'scope':'public_handshake_only',**result,'packet_counts':dict(counts),
        'quic_versions':sorted(v for v in versions if v is not None),
        'traffic_keys_read':False,'application_data_decrypted':False,'packets_sent':False,
        'limitations':['Offers do not prove the selected certificate type; EncryptedExtensions are not available.',
            'No inference of a usable interception or live appearance path is made from negotiation metadata.']}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture',type=Path);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();result=inspect(args.capture)
    if args.output.exists():
        existing=args.output.read_text()
        try:old=json.loads(existing)
        except ValueError:parser.error('Output would overwrite an unrelated file')
        if old.get('scope')!='public_handshake_only':parser.error('Output would overwrite an unrelated report')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
