"""Offline authenticated QUIC decoding of the user's local RUPP-wrapped captures."""
import json
import os
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from aioquic.buffer import Buffer
from aioquic.quic.crypto import CryptoPair
from aioquic.quic.packet import pull_quic_header, pull_ack_frame, QuicPacketType
from aioquic.tls import CipherSuite
from udp_capture import dominant_peer
from atomic_game_plan import publish

ROOT=Path(__file__).resolve().parent



from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
def hello_metadata(data):
    """Classify public handshake metadata, without assuming QUIC means game."""
    from aioquic.tls import pull_client_hello
    result={'server_name':None,'application_protocols':[],'application_protocol_kind':'unclassified_quic'}
    try:
        hello=pull_client_hello(Buffer(data=data))
        protocols=hello.alpn_protocols or []
        result.update(server_name=hello.server_name,application_protocols=protocols)
        if any(p=='h3' or p.startswith('h3-') for p in protocols):
            result['application_protocol_kind']='http3'
        elif 'rbx-rtcio' in protocols:
            # Recognizes the offered game transport, not decoded replication.
            result['application_protocol_kind']='roblox_rtcio'
    except (ValueError,IndexError,BufferError):pass
    return result


def keylog_entries(text):
    """Ignore partial/corrupt log lines without exposing key material."""
    for line in text.splitlines():
        parts=line.split()
        if len(parts)!=3 or parts[0] not in ('CLIENT_TRAFFIC_SECRET_0','SERVER_TRAFFIC_SECRET_0'):continue
        label,random,secret=parts
        try:
            if len(random)!=64 or len(bytes.fromhex(random))!=32:continue
            decoded=bytes.fromhex(secret)
            if len(decoded) not in (32,48):continue
        except ValueError:continue
        yield label,random.lower(),decoded


def save_authenticated_keys(path,client_random,secrets):
    """Save only keys verified against this capture; keep them private locally."""
    content=''.join(f'{label} {client_random} {secret.hex()}\n' for label,secret in sorted(secrets.items()))
    if path.exists() and path.read_text()==content:
        if os.name!='nt':path.chmod(0o600)
        return
    descriptor,name=tempfile.mkstemp(prefix='.authenticated-keys-',dir=path.parent)
    temporary=Path(name)
    try:
        with os.fdopen(descriptor,'w',encoding='ascii') as output:output.write(content)
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def keylog_for_session(client_random,local_keys,global_keys,required_labels=None):
    local_text=local_keys.read_text() if local_keys.exists() else ''
    required_labels=required_labels or {'CLIENT_TRAFFIC_SECRET_0','SERVER_TRAFFIC_SECRET_0'}
    available=set()
    if client_random:
        for label,random,secret in keylog_entries(local_text):
            if random==client_random.lower():available.add(label)
        if required_labels<=available:
            # These are the existing same-session entries; packet AEAD
            # authentication below is unchanged. Do not parse an unrelated,
            # growing application-wide log again on every preparation retry.
            return local_text,'session_file'
    global_text=global_keys.read_text() if global_keys.exists() else ''
    return global_text+'\n'+local_text,'global_and_session_files'


def crypto_frames(payload):
    buf=Buffer(data=payload)
    result=[]
    while not buf.eof():
        kind=buf.pull_uint_var()
        if kind in (0,1):
            continue
        if kind in (2,3):
            pull_ack_frame(buf)
            if kind==3:
                for _ in range(3): buf.pull_uint_var()
        elif kind==6:
            offset,length=buf.pull_uint_var(),buf.pull_uint_var()
            result.append((offset,buf.pull_bytes(length)))
        else:
            break
    return result


def decode(capture_dir=None,server_only=False):
    capture=Path(capture_dir)/'packets.hex' if capture_dir else sorted((_data_root()/'game-udp').glob('*/packets.hex'))[-1]
    packets=[bytes.fromhex(line) for line in capture.read_text().splitlines()]
    metadata=[json.loads(line) for line in (capture.parent/'metadata.jsonl').read_text().splitlines()]
    available=min(len(packets),len(metadata))
    packets,metadata=packets[:available],metadata[:available]
    if metadata:
        peer=dominant_peer(metadata)
        keep=[i for i,item in enumerate(metadata) if tuple(item['peer'])==peer]
        packets=[packets[i] for i in keep]
        metadata=[metadata[i] for i in keep]
    initial_pairs={}
    crypto_streams=defaultdict(dict)
    initial_passed=initial_failed=0
    cid_lengths={}
    initial_pns=defaultdict(int)
    initial_numbers=[]
    for index,raw in enumerate(packets):
        data=raw[raw[3]:]
        if not data[0]&128:
            continue
        buf=Buffer(data=data)
        header=pull_quic_header(buf)
        if header.packet_type==QuicPacketType.RETRY:
            for direction,is_client in [('client',False),('server',True)]:
                initial_pairs[direction]=CryptoPair()
                initial_pairs[direction].setup_initial(cid=header.source_cid,is_client=is_client,version=header.version)
            continue
        if header.packet_type!=QuicPacketType.INITIAL:
            continue
        from_client=metadata[index]['from_client']
        if from_client and not initial_pairs:
            initial_pair=CryptoPair()
            initial_pair.setup_initial(cid=header.destination_cid,is_client=False,version=header.version)
            initial_pairs['client']=initial_pair
            initial_pairs['server']=CryptoPair()
            initial_pairs['server'].setup_initial(cid=header.destination_cid,is_client=True,version=header.version)
        pair=initial_pairs.get('client' if from_client else 'server')
        if not pair:
            continue
        cid_lengths[from_client]=len(header.destination_cid)
        cid_lengths.setdefault(not from_client,len(header.source_cid))
        try:
            plain_header,payload,pn=pair.decrypt_packet(data[:header.packet_length],buf.tell(),initial_pns[from_client])
            initial_pns[from_client]=pn+1
            initial_passed+=1
            initial_numbers.append({'from_client':from_client,'pn':pn,'pn_length':(plain_header[0]&3)+1})
            for offset,chunk in crypto_frames(payload):
                if len(chunk)>len(crypto_streams[from_client].get(offset,b'')):
                    crypto_streams[from_client][offset]=chunk
        except Exception:
            initial_failed+=1
    client_hello=b''
    for offset,chunk in sorted(crypto_streams[True].items()):
        if offset>len(client_hello):break
        overlap=min(len(client_hello)-offset,len(chunk))
        if client_hello[offset:offset+overlap]!=chunk[:overlap]:
            raise ValueError('Conflicting game ClientHello fragments')
        client_hello+=chunk[overlap:]
    complete=(len(client_hello)>=38 and client_hello[0]==1
              and len(client_hello)>=4+int.from_bytes(client_hello[1:4],'big'))
    client_random=client_hello[6:38].hex() if complete else None
    hello_reassembled=bool(client_random)
    protocol=hello_metadata(client_hello) if complete else hello_metadata(b'')
    if client_random:
        (capture.parent/'quic-session.json').write_text(json.dumps({'client_random':client_random,
            'cid_lengths':{str(k):v for k,v in cid_lengths.items()},**protocol},indent=2))
        marker=capture.parent/'game-session-marker.json'
        if marker.exists():
            value=json.loads(marker.read_text())
            update={'application_protocol_kind':protocol['application_protocol_kind']}
            if protocol['application_protocol_kind']=='http3':
                update.update(game_session=False,replication_verified=False)
            if any(value.get(k)!=v for k,v in update.items()):publish(marker,{**value,**update})
    secrets={}
    keylog=[]
    local_keys=capture.parent/'quic-session.keys'
    required={'SERVER_TRAFFIC_SECRET_0'} if server_only else None
    keylog_text,keylog_source=keylog_for_session(client_random,local_keys,_data_root()/'roblox-tls.keys',required_labels=required)
    for label,random,secret in keylog_entries(keylog_text):
        keylog.append((label,random,secret))
        if random==client_random:secrets[label]=secret
    # The capture may start after ClientHello. Try our own logged server traffic
    # secrets against a short-header sample; authentication identifies a session.
    tested=0
    if not secrets and not client_random:
        sample=next((raw[raw[3]:] for i,raw in enumerate(packets)
                     if not metadata[i]['from_client'] and not raw[raw[3]]&128),None)
        if sample:
            for label,random,secret in reversed(keylog):
                if label!='SERVER_TRAFFIC_SECRET_0':
                    continue
                suites=([CipherSuite.AES_256_GCM_SHA384] if len(secret)==48 else
                        [CipherSuite.AES_128_GCM_SHA256,CipherSuite.CHACHA20_POLY1305_SHA256])
                for suite in suites:
                    pair=CryptoPair()
                    pair.recv.setup(cipher_suite=suite,secret=secret,version=1)
                    tested+=1
                    try:
                        pair.decrypt_packet(sample,21,0)
                        client_random=random.lower()
                        break
                    except Exception:
                        pass
                if client_random:
                    break
        if client_random:
            for label,random,secret in keylog:
                if random.lower()==client_random:
                    secrets[label]=secret
    report={'protocol':'QUIC v1 (direct or RUPP-wrapped capture)',**protocol,'authenticated_initial_packets':initial_passed,
            'initial_packet_numbers':initial_numbers,
            'failed_initial_packets':initial_failed,'client_hello_reassembled':hello_reassembled,
            'matching_keylog_labels':sorted(secrets),'connection_id_lengths':{str(k):v for k,v in cid_lengths.items()},
            'own_logged_traffic_secrets_tested':tested,
            'keylog_source':keylog_source,
            'authenticated_application_packets':0,'failed_application_packets':0,
            'application_packet_scope':'server_only' if server_only else 'both'}
    contexts={}
    expected=defaultdict(int, initial_pns)
    seeded=set(initial_pns)
    # Test supported suites through authentication instead of assuming a cipher.
    for from_client,label in [(True,'CLIENT_TRAFFIC_SECRET_0'),(False,'SERVER_TRAFFIC_SECRET_0')]:
        if server_only and from_client:continue
        if label not in secrets:
            continue
        secret=secrets[label]
        suites=([CipherSuite.AES_256_GCM_SHA384] if len(secret)==48 else
                [CipherSuite.AES_128_GCM_SHA256,CipherSuite.CHACHA20_POLY1305_SHA256])
        contexts[from_client]=[]
        for suite in suites:
            pair=CryptoPair()
            pair.recv.setup(cipher_suite=suite,secret=secret,version=1)
            contexts[from_client].append((suite,pair))
    suites_used=Counter()
    authenticated_secrets={}
    with (capture.parent/'quic-decrypted.jsonl').open('w') as output:
        for index,raw in enumerate(packets):
            data=raw[raw[3]:]
            if data[0]&128:
                continue
            from_client=metadata[index]['from_client']
            if server_only and from_client:continue
            candidates=contexts.get(from_client,[])
            if not candidates:
                continue
            success=False
            for suite,pair in candidates:
                try:
                    from quic_counter_seed import starting_counter
                    offset=1+cid_lengths.get(from_client,20)
                    seed=starting_counter(pair,data,offset,expected[from_client] if from_client in seeded else None)
                    header,payload,pn=pair.decrypt_packet(data,offset,seed)
                    seeded.add(from_client)
                    expected[from_client]=max(expected[from_client],pn+1)
                    output.write(json.dumps({'index':index,'from_client':from_client,'packet_number':pn,
                                             'plaintext_hex':payload.hex()})+'\n')
                    report['authenticated_application_packets']+=1
                    label='CLIENT_TRAFFIC_SECRET_0' if from_client else 'SERVER_TRAFFIC_SECRET_0'
                    authenticated_secrets[label]=secrets[label]
                    suites_used[suite.name]+=1
                    success=True
                    break
                except Exception:
                    pass
            if not success:
                report['failed_application_packets']+=1
    report['authenticated_cipher_suites']=dict(suites_used)
    report['authenticated_keylog_labels']=sorted(authenticated_secrets)
    if authenticated_secrets and client_random:
        save_authenticated_keys(local_keys,client_random,authenticated_secrets)
    report['next_expected_packet_numbers']={str(key):value for key,value in expected.items()}
    (capture.parent/'quic-report.json').write_text(json.dumps(report,indent=2))
    return report


if __name__=='__main__':
    print(json.dumps(decode(),indent=2))
