"""Offline authenticated QUIC decoding of the user's local RUPP-wrapped captures."""
import json
from collections import Counter, defaultdict
from pathlib import Path
from aioquic.buffer import Buffer
from aioquic.quic.crypto import CryptoPair
from aioquic.quic.packet import pull_quic_header, pull_ack_frame, QuicPacketType
from aioquic.tls import CipherSuite

ROOT=Path(__file__).resolve().parent


def keylog_for_session(client_random,local_keys,global_keys):
    local_text=local_keys.read_text() if local_keys.exists() else ''
    available=set()
    if client_random:
        for line in local_text.splitlines():
            parts=line.split()
            if len(parts)!=3 or parts[1].lower()!=client_random:continue
            try:secret=bytes.fromhex(parts[2])
            except ValueError:continue
            if len(secret) in (32,48):available.add(parts[0])
        if {'CLIENT_TRAFFIC_SECRET_0','SERVER_TRAFFIC_SECRET_0'}<=available:
            # These are the existing same-session entries; packet AEAD
            # authentication below is unchanged. Do not parse an unrelated,
            # growing application-wide log again on every preparation retry.
            return local_text,'session_file'
    return global_keys.read_text()+'\n'+local_text,'global_and_session_files'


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
    capture=Path(capture_dir)/'packets.hex' if capture_dir else sorted((ROOT/'diagnostics/game-udp').glob('*/packets.hex'))[-1]
    packets=[bytes.fromhex(line) for line in capture.read_text().splitlines()]
    metadata=[json.loads(line) for line in (capture.parent/'metadata.jsonl').read_text().splitlines()]
    available=min(len(packets),len(metadata))
    packets,metadata=packets[:available],metadata[:available]
    peer_counts=Counter(tuple(item['peer']) for item in metadata if not item.get('synthetic_wrapper',False))
    if peer_counts:
        peer=peer_counts.most_common(1)[0][0]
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
        try:
            plain_header,payload,pn=pair.decrypt_packet(data[:header.packet_length],buf.tell(),initial_pns[from_client])
            initial_pns[from_client]=pn+1
            initial_passed+=1
            initial_numbers.append({'from_client':from_client,'pn':pn,'pn_length':(plain_header[0]&3)+1})
            for offset,chunk in crypto_frames(payload):
                crypto_streams[from_client][offset]=chunk
        except Exception:
            initial_failed+=1
    client_hello=b''
    for offset,chunk in sorted(crypto_streams[True].items()):
        if offset==len(client_hello): client_hello+=chunk
    client_random=client_hello[6:38].hex() if len(client_hello)>=38 and client_hello[0]==1 else None
    hello_reassembled=bool(client_random)
    if client_random:
        (capture.parent/'quic-session.json').write_text(json.dumps({'client_random':client_random,
            'cid_lengths':{str(k):v for k,v in cid_lengths.items()}},indent=2))
    secrets={}
    keylog=[]
    local_keys=capture.parent/'quic-session.keys'
    keylog_text,keylog_source=keylog_for_session(client_random,local_keys,ROOT/'diagnostics/roblox-tls.keys')
    for line in keylog_text.splitlines():
        parts=line.split()
        if len(parts)==3 and not line.startswith('#'):
            keylog.append(parts)
        if len(parts)==3 and parts[1].lower()==client_random:
            try:secrets[parts[0]]=bytes.fromhex(parts[2])
            except ValueError:continue
    # The capture may start after ClientHello. Try our own logged server traffic
    # secrets against a short-header sample; authentication identifies a session.
    tested=0
    if not secrets and not client_random:
        sample=next((raw[raw[3]:] for i,raw in enumerate(packets)
                     if not metadata[i]['from_client'] and not raw[raw[3]]&128),None)
        if sample:
            for label,random,hex_secret in reversed(keylog):
                if label!='SERVER_TRAFFIC_SECRET_0':
                    continue
                secret=bytes.fromhex(hex_secret)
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
            for label,random,hex_secret in keylog:
                if random.lower()==client_random:
                    secrets[label]=bytes.fromhex(hex_secret)
    report={'protocol':'QUIC v1 inside RUPP wrapper','authenticated_initial_packets':initial_passed,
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
                    suites_used[suite.name]+=1
                    success=True
                    break
                except Exception:
                    pass
            if not success:
                report['failed_application_packets']+=1
    report['authenticated_cipher_suites']=dict(suites_used)
    report['next_expected_packet_numbers']={str(key):value for key,value in expected.items()}
    (capture.parent/'quic-report.json').write_text(json.dumps(report,indent=2))
    return report


if __name__=='__main__':
    print(json.dumps(decode(),indent=2))
