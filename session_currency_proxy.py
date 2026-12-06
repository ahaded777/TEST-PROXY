"""Currency-only TLS relay using the client's voluntarily emitted session keys.

The real server certificate and TLS handshake are forwarded unchanged.
"""
import argparse
import copy
import asyncio
import hashlib
import hmac
import json
import os
import re
import sys
import h11
from pathlib import Path
from datetime import datetime, timezone

from cryptography.hazmat.primitives.ciphers.aead import AESGCM, ChaCha20Poly1305
from hpack import Decoder, Encoder
from mitmproxy.options import Options
from mitmproxy.proxy.layers import TCPLayer, UDPLayer
from mitmproxy.proxy.layers.tls import parse_client_hello
from mitmproxy.tools.dump import DumpMaster
from local_inventory import LocalInventory
import local_outfits
import local_headshots
from udp_capture import GameCapture
from xmodz_paths import diagnostics_root
import capture_avatar_assets as avatar_asset_capture
import local_cosmetic_preview as cosmetic_preview
import local_robux_display as robux_display
from game_skin_relay import GameSkinRelay
from local_clothing_preview import ClothingPreview
import game_join_metadata

PLAYER_PROCESS = "RobloxPlayer" if sys.platform == "darwin" else "RobloxPlayerBeta"


def local_avatar_read(session,target,method='GET'):
    inventory=getattr(session,'inventory',None)
    if not session.edit or not inventory or method!='GET' or session.host!='avatar.roblox.com':return False
    if not (inventory.avatar_route(session.host,target) or '/avatar-fetch' in target.split('?')[0]):return False
    return str(inventory.avatar_user(target)) in inventory.data.get('localAvatars',{})


def avatar_request_headers(session,target,method,headers):
    """Local selections have no corresponding upstream validator or cache epoch."""
    if not local_avatar_read(session,target,method):return headers
    def name(key):return key.decode('ascii').lower() if isinstance(key,bytes) else key.lower()
    result=[(k,v) for k,v in headers if name(k) not in ('if-none-match','if-modified-since','cache-control')]
    result.append((b'cache-control',b'no-cache') if headers and isinstance(headers[0][0],bytes)
                  else ('cache-control','no-cache'))
    return result


def local_avatar_result(inventory, target, fields, baseline, expected_user=None):
    """Reject unsupported local updates without corrupting state or closing TLS."""
    snapshot=copy.deepcopy(inventory.data)
    if expected_user is not None and str(inventory.data.get('activeUserId'))!=str(expected_user):
        return 409,{'errors':[{'code':0,'message':'Account changed while the avatar update was pending; please retry.'}]}
    try:
        if not isinstance(fields,dict):raise ValueError('Avatar update must be an object')
        inventory.apply_avatar(target,fields,baseline)
        return 200,inventory.avatar_update_result()
    except (ValueError,TypeError,KeyError,AttributeError,IndexError):
        inventory.data=snapshot
        print('[LOCAL AVATAR REJECTED] Unsupported update; previous selection preserved',flush=True)
        return 400,{'errors':[{'code':0,'message':'Unsupported local avatar update; previous selection preserved.'}]}
    except OSError:
        inventory.data=snapshot
        print('[LOCAL AVATAR REJECTED] Local state save failed; previous selection preserved',flush=True)
        return 503,{'errors':[{'code':0,'message':'Local avatar state could not be saved; please retry.'}]}


def decode_response_body(body,encoding_name):
    """A malformed upstream body must not terminate an otherwise valid HTTP flow."""
    from mitmproxy.net import encoding
    try:return encoding.decode(body,encoding_name)
    except (ValueError,UnicodeError,OSError):
        print('[BODY UNCHANGED] Could not decode upstream content encoding',flush=True)
        return None


def expand(secret, label, size, digest):
    label = b"tls13 " + label
    info = size.to_bytes(2, "big") + bytes([len(label)]) + label + b"\0"
    result = previous = b""
    for counter in range(1, 256):
        previous = hmac.new(secret, previous + info + bytes([counter]), digest).digest()
        result += previous
        if len(result) >= size:
            return result[:size]
    raise ValueError("HKDF length exceeded")


class Keys:
    def __init__(self, path):
        self.path = Path(path)
        self.values = {}
        self.offset=0
        self.pending=b''
        self.identity=None

    def get(self, label, random):
        try:
            with self.path.open('rb') as source:
                stat=os.fstat(source.fileno());identity=(stat.st_dev,stat.st_ino)
                if identity!=self.identity or stat.st_size<self.offset:
                    self.offset=0;self.pending=b'';self.values.clear();self.identity=identity
                source.seek(self.offset)
                appended=source.read();self.offset=source.tell()
            lines=(self.pending+appended).split(b'\n');self.pending=lines.pop()
            for line in lines:
                fields=line.split()
                if len(fields)!=3 or fields[0].startswith(b'#'):continue
                try:
                    label_value,random_value=fields[0].decode('ascii'),fields[1].decode('ascii').lower()
                    secret=bytes.fromhex(fields[2].decode('ascii'))
                    if len(random_value)!=64 or len(secret) not in (32,48):continue
                    bytes.fromhex(random_value)
                except (ValueError,UnicodeError):continue
                self.values[(label_value,random_value)]=secret
        except OSError:
            pass
        return self.values.get((label, random))


class RecordDirection:
    def __init__(self, session, client):
        self.session, self.client = session, client
        self.buffer = bytearray()
        self.sequence = None
        self.out_sequence = None
        self.aead = self.iv = None

    def setup(self):
        if self.aead:
            return True
        label = "CLIENT_TRAFFIC_SECRET_0" if self.client else "SERVER_TRAFFIC_SECRET_0"
        secret = self.session.keys.get(label, self.session.random)
        if secret is None or self.session.cipher is None:
            return False
        cipher = self.session.cipher
        digest = hashlib.sha384 if cipher == 0x1302 else hashlib.sha256
        keylen = 16 if cipher == 0x1301 else 32
        key = expand(secret, b"key", keylen, digest)
        self.iv = expand(secret, b"iv", 12, digest)
        self.aead = ChaCha20Poly1305(key) if cipher == 0x1303 else AESGCM(key)
        return True

    def nonce(self, sequence):
        return (int.from_bytes(self.iv, "big") ^ sequence).to_bytes(12, "big")

    def decode(self, record):
        if not self.setup():
            return None
        candidates = range(32) if self.sequence is None else [self.sequence]
        for sequence in candidates:
            try:
                plain = self.aead.decrypt(self.nonce(sequence), record[5:], record[:5])
            except Exception:
                continue
            if self.sequence is None:
                self.out_sequence = sequence
                print(f"[DECRYPTED] {'client' if self.client else 'server'} TLS 1.3 application records", flush=True)
            self.sequence = sequence + 1
            plain = plain.rstrip(b"\0")
            if not plain:
                raise ValueError("Empty TLS inner plaintext")
            return plain[-1], plain[:-1]
        return None

    def encode(self, kind, payload):
        plain = payload + bytes([kind])
        header = b"\x17\x03\x03" + (len(plain) + 16).to_bytes(2, "big")
        result = header + self.aead.encrypt(self.nonce(self.out_sequence), plain, header)
        self.out_sequence += 1
        return result

    def is_client_handshake(self, record):
        """Recognize genuine encrypted handshake records before application data."""
        secret = self.session.keys.get("CLIENT_HANDSHAKE_TRAFFIC_SECRET", self.session.random)
        cipher = self.session.cipher
        if secret is None or cipher not in (0x1301, 0x1302, 0x1303):
            return False
        digest = hashlib.sha384 if cipher == 0x1302 else hashlib.sha256
        key = expand(secret, b"key", 16 if cipher == 0x1301 else 32, digest)
        iv = expand(secret, b"iv", 12, digest)
        aead = ChaCha20Poly1305(key) if cipher == 0x1303 else AESGCM(key)
        for sequence in range(8):
            try:
                nonce = (int.from_bytes(iv, "big") ^ sequence).to_bytes(12, "big")
                plain = aead.decrypt(nonce, record[5:], record[:5]).rstrip(b"\0")
                if plain and plain[-1] == 22:
                    return True
            except Exception:
                continue
        return False

    def feed(self, data):
        self.buffer.extend(data)
        output = bytearray()
        while len(self.buffer) >= 5:
            size = 5 + int.from_bytes(self.buffer[3:5], "big")
            if len(self.buffer) < size:
                break
            record = bytes(self.buffer[:size])
            del self.buffer[:size]
            if not self.client and record[0] == 22:
                self.session.server_hello(record[5:])
            decoded = self.decode(record) if record[0] == 23 else None
            if decoded:
                kind, payload = decoded
                if kind == 23:
                    payload = self.session.http.feed(payload, self.client)
                rewrite_client = self.client and (self.session.simulate_purchases or
                    self.session.edit and getattr(self.session,'inventory',None) is not None)
                if (self.client and not rewrite_client) or not self.session.edit:
                    output.extend(record)
                elif kind != 23 or payload:
                    # Frames can expand slightly when the new balance has more digits.
                    for offset in range(0, max(1, len(payload)), 16000):
                        output.extend(self.encode(kind, payload[offset:offset + 16000]))
            else:
                if (self.client and (self.session.simulate_purchases or
                        self.session.edit and getattr(self.session,'inventory',None) is not None) and record[0] == 23
                        and not self.is_client_handshake(record)):
                    raise ValueError("Mock mode blocked undecodable client application data")
                output.extend(record)
        return bytes(output)


def frame(kind, flags, stream, payload):
    return len(payload).to_bytes(3, "big") + bytes([kind, flags]) + stream.to_bytes(4, "big") + payload


def is_purchase(method, path):
    if re.search(r'/checkout/v\d+/(?:offers|cart-pricing)/?$',path.split('?')[0]):return False
    return method not in ("GET", "HEAD", "OPTIONS") and any(word in path.lower() for word in ("purchas", "checkout", 'avatar-marketplace-orders'))


def record_local_purchase(session, target, raw):
    inventory = getattr(session, 'inventory', None)
    if not inventory:
        return True
    try:
        fields = json.loads(raw or b'{}')
    except (ValueError, UnicodeError):
        fields = {}
    success = inventory.record(target, fields if isinstance(fields, dict) else {})
    look=re.search(r'/look-api/v\d+/looks/(\d+)/purchase',target)
    if look:
        try:
            details=json.loads((diagnostics_root()/f'look-{look[1]}.json').read_text())
            items=details.get('look',{}).get('items',[])
            success=inventory.record_purchase_items(target,{'items':items}) and success
            if success:local_outfits.save_purchased_look(inventory,details.get('look',details))
        except (OSError,ValueError,AttributeError):
            print('[LOCAL INVENTORY] Look details unavailable; inventory recording deferred',flush=True)
            success=False
    return success


def local_purchase_response(session, path, raw):
    try:
        fields=json.loads(raw or b'{}')
    except (ValueError,UnicodeError):
        fields={}
    inventory=getattr(session,'inventory',None)
    native_wallet=getattr(session,'native_wallet',None)
    if (inventory and native_wallet is not None and
            (native_wallet.wallet_user is None or
             native_wallet.wallet_user != inventory.data.get('activeUserId'))):
        return 409, {'simulation':True,'purchased':False,'success':False,
            'reason':'LocalAccountNotReady','errorMessage':'Waiting for the current authenticated account. No Roblox purchase was sent.'}
    result=mock_payload(path, fields if isinstance(fields,dict) else {}, inventory)
    snapshot=None
    if inventory:
        import copy
        snapshot=copy.deepcopy(inventory.data)
    try:
        if record_local_purchase(session,path,raw):
            return 200,result
    except OSError as error:
        if inventory and snapshot is not None:inventory.data=snapshot
        print(f'[LOCAL INVENTORY] Simulated purchase could not be saved: {type(error).__name__}',flush=True)
        result.update({'purchased':False,'success':False,'purchaseResult':'Failure',
            'reason':'LocalSaveFailed','statusCode':503,
            'errorMessage':'The local purchase preview could not be saved. No Roblox purchase was sent.'})
        return 503,result
    result.update({'purchased':False,'success':False,'purchaseResult':'Failure',
        'reason':'InsufficientFunds','statusCode':400,
        'errorMessage':'The local preview balance is too low, or the item price is unavailable.'})
    return 400,result


def capture_purchase(session, path, status, headers, body):
    """Save only completed purchase responses; never expose request credentials."""
    if not getattr(session, 'capture_purchases', False):
        return
    if not re.search(r'/purchase(?:-item|-resale)?/?$|/purchases/products/\d+/?$', path):
        return
    from mitmproxy.net import encoding
    session.output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    clean = {str(k).lower(): str(v) for k,v in headers}
    decoded = encoding.decode(body, clean.get('content-encoding', 'identity')) if body else b''
    filename = f'genuine-purchase-{stamp}.json'
    try:
        content = json.dumps(json.loads(decoded), indent=2)
        (session.output / filename).write_text(content, encoding='utf8')
    except (ValueError, UnicodeError):
        filename = filename.replace('.json', '.bin')
        (session.output / filename).write_bytes(decoded)
    metadata = {'mode': 'genuine-passive-capture', 'host': session.host,
                'path': path, 'status': status, 'body_file': filename,
                'captured_at_utc': stamp, 'response_bytes': len(decoded)}
    (session.output / 'genuine-purchase-latest.json').write_text(json.dumps(metadata, indent=2))
    print(f'[GENUINE PURCHASE CAPTURED] status={status}; response saved to {filename}', flush=True)


def order_item_metadata(inventory, item):
    """Find learned catalog metadata for one cart line item."""
    metadata=getattr(inventory,'data',{}).get('metadata',{}) if inventory else {}
    cid=item.get('collectibleItemId')
    if cid and isinstance(metadata.get(str(cid)),dict):return metadata[str(cid)]
    product=item.get('collectibleProductId')
    for meta in metadata.values():
        if not isinstance(meta,dict):continue
        if cid and meta.get('collectibleItemId')==cid:return meta
        if product and meta.get('collectibleProductId')==product:return meta
    return None



def mock_payload(path, fields=None, inventory=None):
    result = {"purchased": True, "reason": "Success", "purchaseResult": "Success",
              "success": True, "statusCode": 200, "errorMessage": None,
              "shortfallPrice": 0, "retryAfter": 0, "simulation": True}
    if 'avatar-marketplace-orders' in path and isinstance(fields,dict):
        import copy
        groups=copy.deepcopy(fields.get('fulfillmentGroups',[]))
        if isinstance(groups,list):
            for group in groups:
                if not isinstance(group,dict):continue
                group['status']='SUCCEEDED'
                for item in group.get('lineItems',[]):
                    if not isinstance(item,dict):continue
                    item['status']='SUCCEEDED'
                    # The cart matches results by assetId/bundleId, which the
                    # request lines (collectible IDs only) do not carry.
                    if not item.get('assetId') and not item.get('bundleId'):
                        meta=order_item_metadata(inventory,item)
                        if meta and meta.get('id'):
                            key='bundleId' if meta.get('itemType')=='Bundle' else 'assetId'
                            item[key]=str(meta['id'])
            result.update({'status':'SUCCEEDED','fulfillmentGroups':groups})
    if re.search(r'/marketplace-sales/v\d+/item/[^/]+/purchase-(?:item|resale)/?$', path):
        # Verified against this client's genuine HTTP 200 purchase-item capture.
        result = {'purchaseResult': 'Purchase transaction success', 'purchased': True,
                  'pending': False, 'errorMessage': None, 'simulation': True}
    product = re.search(r"/products/(\d+)", path)
    if product:
        result["productId"] = int(product[1])
    for name in ("assetId", "collectibleItemId", "collectibleProductId"):
        if isinstance(fields, dict) and name in fields:
            result[name] = fields[name]
    look_match = re.search(r"/look-api/v\d+/looks/(\d+)/purchase", path)
    if look_match:
        look_id = look_match[1]
        details_path = diagnostics_root() / f'look-{look_id}.json'
        try:
            details = json.loads(details_path.read_text())
        except (OSError, ValueError):
            # Public, read-only metadata; never send the blocked purchase request.
            import urllib.request
            with urllib.request.urlopen(f'https://apis.roblox.com/look-api/v2/looks/{look_id}', timeout=5) as response:
                details = json.load(response)
            details_path.parent.mkdir(parents=True, exist_ok=True)
            details_path.write_text(json.dumps(details))
        items = details.get('look', {}).get('items', [])
        results = []
        for item in items:
            results.append({
                'id': item.get('id'), 'itemId': item.get('id'),
                'itemType': item.get('itemType', 'Asset'),
                'collectibleItemId': item.get('collectibleItemId'),
                'purchased': True, 'success': True, 'status': 'Success',
                'purchaseStatus': 'Success', 'purchaseResult': 'Success',
                'reason': 'Success', 'simulation': True,
            })
        result.update({'lookId': look_id, 'status': 'Success', 'purchaseStatus': 'Success',
                       'purchaseLookStatus':'Success',
                       'assetPurchaseStatus':{str(item['id']):'Success' for item in items if item.get('id') and item.get('itemType','Asset')=='Asset'},
                       'bundlePurchaseStatus':{str(item['id']):'Success' for item in items if item.get('id') and item.get('itemType')=='Bundle'},
                       'purchaseResults': results, 'purchasedItems': results,
                       'itemPurchaseResults': results, 'failedItems': [], 'errors': []})
    # A local fixture can be refined without restarting the application/relay.
    fixture = diagnostics_root() / 'purchase-response-override.json'
    if fixture.exists():
        override = json.loads(fixture.read_text())
        if isinstance(override, dict):
            result.update(override)
            result['simulation'] = True
    return result



class HTTP1:
    def __init__(self, session):
        self.session = session
        self.client = h11.Connection(h11.SERVER, max_incomplete_event_size=131072)
        self.server = h11.Connection(h11.CLIENT, max_incomplete_event_size=131072)
        self.mock = False
        self.path = ""
        self.body = bytearray()
        self.response = None
        self.hold = False
        self.capture = False
        self.request_body = bytearray()
        self.target = ''
        self.method = 'GET'

    def feed(self, data, client):
        source, destination = (self.client, self.server) if client else (self.server, self.client)
        source.receive_data(data)
        out = bytearray()
        while True:
            event = source.next_event()
            if event is h11.NEED_DATA or event is h11.PAUSED:
                break
            if isinstance(event, h11.Request):
                self.target = event.target.decode('ascii', 'replace')
                avatar_asset_capture.capture_request(self.session,self.target,[(k.decode(),v.decode()) for k,v in event.headers])
                self.path = self.target.split('?')[0]
                method = event.method.decode('ascii')
                self.method=method
                local_headshots.observe_avatar_request(self.session,self.target,method,[(k.decode(),v.decode()) for k,v in event.headers])
                inventory = getattr(self.session, 'inventory', None)
                self.theme_mock=False
                self.theme_candidate=bool(inventory and self.session.edit and method=='POST'
                    and inventory.theme_settings_route(self.session.host,self.target))
                self.theme_request=event if self.theme_candidate else None
                self.avatar_mock = bool(self.session.edit and inventory and inventory.avatar_write(self.session.host, method, self.target))
                self.avatar_user=inventory.data.get('activeUserId') if self.avatar_mock else None
                self.outfit_mock=bool(self.session.edit and inventory and local_outfits.intercepted(inventory,self.session.host,method,self.target))
                self.mock = self.session.simulate_purchases and is_purchase(method, self.path)
                self.mock = self.mock or self.avatar_mock or self.outfit_mock
                self.mock_user=inventory.data.get('activeUserId') if self.mock and inventory else None
                self.capture = getattr(self.session, 'capture_purchases', False) and is_purchase(method, self.path)
                self.capture_asset = getattr(self.session, 'capture_avatar_assets', False)
                self.body.clear()
                self.request_body.clear()
                print(f"[REQUEST HTTP1] {method} {self.path}", flush=True)
                if self.theme_candidate:continue
                if self.mock:
                    replacement = f"/v4/avatar/users/{inventory.data.get('activeUserId')}" if self.avatar_mock else '/__local_purchase_simulation_probe__'
                    event = h11.Request(method=b'GET', target=replacement.encode(),
                                        headers=[(b'host', self.session.host.encode()), (b'accept', b'application/json')])
                    out.extend(destination.send(event))
                    out.extend(destination.send(h11.EndOfMessage()))
                    print(f"[MOCK BLOCKED] {method} {self.path}; original mutation NOT forwarded", flush=True)
                    continue
                fresh_headers=avatar_request_headers(self.session,self.target,method,event.headers)
                if fresh_headers is not event.headers:
                    event=h11.Request(method=event.method,target=event.target,headers=fresh_headers,http_version=event.http_version)
            elif isinstance(event, h11.Response):
                self.response = event
                self.hold = self.mock or robux_display.interested(self.session.host, self.target, self.method)
                inventory = getattr(self.session, 'inventory', None)
                self.hold = self.hold or bool(inventory and inventory.interested(self.session.host, self.target))
                self.page_preview=bool(getattr(self.session,'page_preview',False)
                    and cosmetic_preview.matches(self.session.host,self.target,self.method))
                self.hold=self.hold or self.page_preview
                preview=getattr(self.session,'clothing_preview',None)
                self.hold=self.hold or bool(preview and preview.interested(self.session.host,self.target))
                self.body.clear()
                if self.hold:
                    continue
            elif isinstance(event, h11.Data):
                if client and (getattr(self,'theme_candidate',False) or len(self.request_body) < 262144):
                    self.request_body.extend(event.data)
                if client and getattr(self,'theme_candidate',False):continue
                if client and self.mock:
                    continue
                if not client and self.hold:
                    self.body.extend(event.data)
                    continue
                if not client and (self.capture or getattr(self,'capture_asset',False)) and len(self.body)<32*1024*1024:
                    self.body.extend(event.data)
            elif isinstance(event, h11.EndOfMessage):
                if client and getattr(self,'theme_candidate',False):
                    self.theme_candidate=False
                    inventory=self.session.inventory
                    try:fields=json.loads(bytes(self.request_body))
                    except (ValueError,UnicodeError):fields=None
                    if inventory.theme_update_fields(fields) and inventory.data.get('activeUserId'):
                        self.mock=True;self.theme_mock=True
                        inventory.apply_theme(fields)
                        out.extend(destination.send(h11.Request(method=b'GET',target=self.target.encode(),
                            headers=[(b'host',self.session.host.encode()),(b'accept',b'application/json')]
                            +[(k,v) for k,v in self.theme_request.headers if k in (b'cookie',b'authorization')])))
                        print('[LOCAL THEME] Theme write kept local; substituted settings read',flush=True)
                    else:
                        out.extend(destination.send(self.theme_request))
                        if self.request_body:out.extend(destination.send(h11.Data(data=bytes(self.request_body))))
                    out.extend(destination.send(event))
                    continue
                if client:
                    inventory=getattr(self.session,'inventory',None)
                    if inventory and inventory.theme_settings_route(self.session.host,self.target):
                        try:inventory.observe_theme_settings(self.session.host,self.target,
                            json.loads(bytes(self.request_body)),request=True)
                        except (ValueError,UnicodeError):pass
                if client and self.mock:
                    continue
                if not client and self.capture:
                    capture_purchase(self.session, self.path, self.response.status_code,
                                     [(k.decode(), v.decode()) for k,v in self.response.headers], bytes(self.body))
                if not client and getattr(self,'capture_asset',False):
                    avatar_asset_capture.capture(self.session,self.target,self.response.status_code,
                        [(k.decode(),v.decode()) for k,v in self.response.headers],bytes(self.body),bytes(self.request_body))
                    game_join_metadata.observe(self.session,self.target,self.response.status_code,
                        [(k.decode(),v.decode()) for k,v in self.response.headers],bytes(self.body))
                if not client and self.hold:
                    from mitmproxy.net import encoding
                    headers = dict(self.response.headers)
                    if self.mock:
                        account_conflict=bool(self.mock_user is not None and self.session.inventory and
                            str(self.session.inventory.data.get('activeUserId'))!=str(self.mock_user))
                        purchase_status=200
                        if account_conflict:
                            parsed={'errors':[{'code':0,'message':'Account changed while the local update was pending; please retry.'}]}
                        elif getattr(self,'outfit_mock',False):
                            fields=json.loads(bytes(self.request_body) or b'{}')
                            parsed=local_outfits.handle(self.session.inventory,self.method,self.target,fields)
                        elif getattr(self,'theme_mock',False):
                            enc=headers.get(b'content-encoding',b'identity').decode()
                            parsed=json.loads(encoding.decode(bytes(self.body),enc))
                            if self.response.status_code!=200 or not isinstance(parsed,dict):
                                raise ValueError('Local theme settings read did not succeed')
                            parsed=self.session.inventory.theme_response(self.session.host,self.target,parsed)
                        elif self.avatar_mock:
                            enc = headers.get(b'content-encoding', b'identity').decode()
                            try:baseline = json.loads(encoding.decode(bytes(self.body), enc))
                            except (ValueError,UnicodeError):baseline=None
                            try:fields = json.loads(bytes(self.request_body) or b'{}')
                            except (ValueError,UnicodeError):fields=None
                            avatar_status,parsed=local_avatar_result(self.session.inventory,self.target,fields,baseline,self.avatar_user)
                        else:
                            purchase_status,parsed = local_purchase_response(
                                self.session,self.path,bytes(self.request_body))
                        body = json.dumps(parsed, separators=(',', ':')).encode()
                        status = 409 if account_conflict else avatar_status if self.avatar_mock else purchase_status
                        self.session.output.mkdir(parents=True, exist_ok=True)
                        if not self.avatar_mock and not getattr(self,'theme_mock',False) and not getattr(self,'outfit_mock',False):
                            (self.session.output / 'mock-purchase-response.json').write_text(json.dumps(parsed, indent=2))
                            (self.session.output / 'mock-purchase-request.json').write_text(json.dumps({'method': 'blocked', 'path': self.path}, indent=2))
                        print('[MOCK RESPONSE SENT] local HTTP1 response; original mutation was blocked', flush=True)
                        response_headers = [(b'content-type', b'application/json'), (b'x-local-simulation', b'true')]
                    else:
                        enc = headers.get(b'content-encoding', b'identity').decode()
                        body = bytes(self.body)
                        body = robux_display.process_response(self.session, self.target, self.method,
                            self.response.status_code, [(k.decode(), v.decode()) for k, v in self.response.headers], body)
                        plain=decode_response_body(body,enc) if body else b''
                        status = self.response.status_code
                        preview=getattr(self.session,'clothing_preview',None)
                        changed=preview.rewrite(self.session.host,self.target,status,
                            [(k.decode(),v.decode()) for k,v in self.response.headers],body) if preview else None
                        if changed is not None:
                            changed_headers,body=changed
                            self.response=h11.Response(status_code=status,
                                headers=[(k.encode(),v.encode()) for k,v in changed_headers])
                            headers=dict(self.response.headers)
                            enc=headers.get(b'content-encoding',b'identity').decode()
                            plain=decode_response_body(body,enc) if body else b''
                        inventory=getattr(self.session,'inventory',None)
                        portrait=local_headshots.image_payload(inventory,self.session.host,self.target) if inventory and self.method=='GET' else None
                        modal=inventory.startup_modal_preview(self.session.host,self.target,self.method,status,
                            plain if plain is not None else b'') if inventory else None
                        if portrait is not None:
                            status=200;body=portrait
                        elif modal is not None:
                            status=200
                            body=encoding.encode(json.dumps(modal,separators=(',',':')).encode(),enc)
                        elif self.page_preview and plain is not None:
                            changed=cosmetic_preview.rewrite(self.session.host,self.target,status,
                                [(k.decode(),v.decode()) for k,v in self.response.headers],plain,self.method)
                            body=encoding.encode(changed,enc)
                        else:
                            try:parsed = json.loads(plain) if plain else None
                            except (ValueError,UnicodeError):parsed=None
                            inventory = getattr(self.session, 'inventory', None)
                            if inventory and status == 200 and parsed is not None:
                                if self.session.edit:parsed = inventory.merge(self.session.host, self.target, parsed)
                                else:inventory.observe(self.session.host,self.target,parsed)
                                body = encoding.encode(json.dumps(parsed, separators=(',', ':')).encode(), enc)
                        response_headers = [(k,v) for k,v in self.response.headers if k not in (b'content-length', b'transfer-encoding', b'etag', b'cache-control',b'content-md5',b'digest')]
                        if self.page_preview:
                            response_headers=cosmetic_preview.rewrite_headers(
                                self.session.host,self.target,response_headers,self.method)
                        if modal is not None:
                            response_headers=[(k,v) for k,v in response_headers if k!=b'content-type']
                            response_headers.append((b'content-type',b'application/json'))
                        if portrait is not None:
                            response_headers=[(k,v) for k,v in response_headers if k not in (b'content-type',b'content-encoding')]
                            response_headers.append((b'content-type',b'image/png'))
                    response_headers += [(b'content-length', str(len(body)).encode()), (b'cache-control', b'no-store')]
                    out.extend(destination.send(h11.Response(status_code=status, headers=response_headers)))
                    out.extend(destination.send(h11.Data(data=body)))
                    out.extend(destination.send(h11.EndOfMessage()))
                    self.hold = False
                else:
                    out.extend(destination.send(event))
                if self.client.our_state is h11.DONE and self.client.their_state is h11.DONE and self.server.our_state is h11.DONE and self.server.their_state is h11.DONE:
                    self.client.start_next_cycle(); self.server.start_next_cycle()
                continue
            elif isinstance(event, h11.ConnectionClosed):
                break
            out.extend(destination.send(event))
        return bytes(out)


class HTTP2:
    PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"

    def __init__(self, session):
        self.session = session
        self.buffers = {True: bytearray(), False: bytearray()}
        self.decoders = {True: Decoder(), False: Decoder()}
        self.encoder = Encoder()
        self.client_encoder = Encoder()
        self.preface = False
        self.headers = {True: {}, False: {}}
        self.blocks = {True: {}, False: {}}
        self.bodies = {}
        self.pending = {}
        self.mock_streams = {}
        self.request_bodies = {}
        self.http1 = None

    def release_stream(self,stream):
        for direction in (True,False):
            self.headers[direction].pop(stream,None)
            self.blocks[direction].pop(stream,None)
        for table in (self.bodies,self.pending,self.mock_streams,self.request_bodies):
            table.pop(stream,None)

    def feed(self, data, client):
        if self.http1:
            return self.http1.feed(data, client)
        buffer = self.buffers[client]
        buffer.extend(data)
        out = bytearray()
        if client and not self.preface:
            if len(buffer) < len(self.PREFACE):
                return b""
            if not buffer.startswith(self.PREFACE):
                if re.match(rb"[A-Z]+ /", buffer):
                    self.http1 = HTTP1(self.session)
                    raw = bytes(buffer); buffer.clear()
                    return self.http1.feed(raw, True)
                raise ValueError("Unsupported application protocol; request blocked")
            del buffer[:len(self.PREFACE)]
            self.preface = True
            out.extend(self.PREFACE)
        while len(buffer) >= 9:
            size = int.from_bytes(buffer[:3], "big")
            if len(buffer) < size + 9:
                break
            raw = bytes(buffer[:size + 9]); del buffer[:size + 9]
            kind, flags = raw[3:5]
            stream = int.from_bytes(raw[5:9], "big") & 0x7fffffff
            payload = raw[9:]
            if kind==3:
                self.release_stream(stream)
                out.extend(raw)
                continue
            if kind == 4 and not flags & 1:
                for i in range(0, len(payload), 6):
                    setting = int.from_bytes(payload[i:i+2], "big")
                    value = int.from_bytes(payload[i+2:i+6], "big")
                    if setting == 1:
                        self.decoders[not client].max_allowed_table_size = value
                        if client:
                            self.encoder.header_table_size = value
                        else:
                            self.client_encoder.header_table_size = value
            if kind in (1, 9):
                block = payload
                if kind == 1:
                    if flags & 8:
                        block = block[1:len(block)-block[0]]
                    if flags & 32:
                        block = block[5:]
                    self.blocks[client][stream] = [bytearray(), flags & 1]
                entry = self.blocks[client][stream]
                entry[0].extend(block)
                if flags & 4:
                    headers = self.decoders[client].decode(bytes(entry[0]))
                    self.headers[client][stream] = headers
                    del self.blocks[client][stream]
                    if not client and entry[1] and getattr(self.session,'capture_avatar_assets',False):
                        avatar_asset_capture.capture(self.session,dict(self.headers[True].get(stream,[])).get(':path',''),
                                             dict(headers).get(':status'),headers,b'')
                    if client:
                        path = dict(headers).get(":path", "")
                        local_headshots.observe_avatar_request(self.session,path,dict(headers).get(':method','GET'),headers)
                        avatar_asset_capture.capture_request(self.session,path,headers)
                        print(f"[REQUEST] {path.split('?')[0]}", flush=True)
                        if self.session.simulate_purchases or (self.session.edit and getattr(self.session,'inventory',None)):
                            method = dict(headers).get(":method", "GET")
                            # Cover item purchase endpoints and block matching mutations.
                            # No original headers/body for these calls reach Roblox.
                            mock = self.session.simulate_purchases and is_purchase(method, path)
                            inventory = getattr(self.session, 'inventory', None)
                            avatar_mock = bool(self.session.edit and inventory and inventory.avatar_write(self.session.host, method, path))
                            outfit_mock=bool(self.session.edit and inventory and local_outfits.intercepted(inventory,self.session.host,method,path))
                            mock = mock or avatar_mock or outfit_mock
                            if mock:
                                self.mock_streams[stream] = {"method": method, "path": path.split("?")[0], 'kind': 'outfit' if outfit_mock else 'avatar' if avatar_mock else 'purchase'}
                                if inventory:self.mock_streams[stream]['userId']=inventory.data.get('activeUserId')
                                self.request_bodies[stream] = bytearray()
                                headers = [
                                    (":method", "GET"), (":scheme", "https"),
                                    (":authority", self.session.host),
                                    (":path", f"/v4/avatar/users/{inventory.data.get('activeUserId')}" if avatar_mock else "/__local_purchase_simulation_probe__"),
                                    ("accept", "application/json"),
                                ]
                                print(f"[MOCK BLOCKED] {method} {path.split('?')[0]}; original purchase NOT forwarded", flush=True)
                            else:headers=avatar_request_headers(self.session,path,method,headers)
                            # Every client header block gets re-encoded, preserving HPACK
                            # consistency after changing one block on a shared connection.
                            out.extend(frame(1, 4 | (1 if mock else entry[1]), stream, self.client_encoder.encode(headers)))
                    elif self.session.edit:
                        request = dict(self.headers[True].get(stream, []))
                        target = request.get(':path', '')
                        inventory = getattr(self.session, 'inventory', None)
                        page_preview=getattr(self.session,'page_preview',False) and cosmetic_preview.matches(
                            self.session.host,target,request.get(':method','GET'))
                        clothing_preview=getattr(self.session,'clothing_preview',None)
                        if (robux_display.interested(self.session.host, target, request.get(':method', 'GET')) or stream in self.mock_streams or inventory and inventory.interested(self.session.host, target) or page_preview
                                or clothing_preview and clothing_preview.interested(self.session.host,target)):
                            self.pending[stream] = (headers, entry[1])
                            if entry[1]:
                                out.extend(self.finish(stream))
                        else:
                            out.extend(frame(1, 4 | entry[1], stream, self.encoder.encode(headers)))
                            if entry[1]:self.release_stream(stream)
                    elif entry[1] and not client:
                        self.report(stream,b'')
                        self.release_stream(stream)
                # All server headers must use our own consistent HPACK table.
                if not client and self.session.edit:
                    continue
                if client and (self.session.simulate_purchases or (self.session.edit and getattr(self.session,'inventory',None))):
                    continue
            elif kind == 0 and client and stream in self.mock_streams:
                body = payload
                if flags & 8:
                    body = body[1:len(body)-body[0]]
                self.request_bodies[stream].extend(body)
                # The harmless substituted GET was ended in its HEADERS frame.
                # Suppress all original purchase DATA frames, including retries.
                continue
            elif kind == 0 and not client:
                body = payload
                if flags & 8:
                    body = body[1:len(body)-body[0]]
                self.bodies.setdefault(stream, bytearray()).extend(body)
                if stream in self.pending:
                    if flags & 1:
                        out.extend(self.finish(stream))
                    continue
                if flags & 1:
                    self.report(stream, bytes(self.bodies.pop(stream)))
                    self.release_stream(stream)
            out.extend(raw)
        return bytes(out)

    def report(self, stream, body):
        headers = dict(self.headers[False].get(stream, []))
        print(f"[RESPONSE] stream={stream} status={headers.get(':status')} bytes={len(body)} encoding={headers.get('content-encoding', 'identity')}", flush=True)
        request = dict(self.headers[True].get(stream, []))
        if not self.session.edit:
            robux_display.process_response(self.session, request.get(':path', ''), request.get(':method', 'GET'),
                headers.get(':status'), self.headers[False].get(stream, []), body)
        inventory=getattr(self.session,'inventory',None)
        if inventory and not self.session.edit and headers.get(':status')=='200' and inventory.interested(self.session.host,request.get(':path','')):
            try:
                from mitmproxy.net import encoding
                inventory.observe(self.session.host,request.get(':path',''),json.loads(encoding.decode(body,headers.get('content-encoding','identity'))))
            except (ValueError,UnicodeError):pass
        avatar_asset_capture.capture(self.session,request.get(':path',''),headers.get(':status'),
                             self.headers[False].get(stream,[]),body)
        game_join_metadata.observe(self.session,request.get(':path',''),headers.get(':status'),
                                   self.headers[False].get(stream,[]),body)
        capture_purchase(self.session, request.get(':path', ''), headers.get(':status'),
                         self.headers[False].get(stream, []), body)
        if robux_display.balance_route(self.session.host, request.get(':path', ''), request.get(':method', 'GET')):
            self.session.output.mkdir(parents=True, exist_ok=True)
            (self.session.output / "currency-response.bin").write_bytes(body)
            (self.session.output / "currency-response-headers.json").write_text(json.dumps(headers, indent=2))

    def finish(self, stream):
        try:return self.finish_response(stream)
        finally:self.release_stream(stream)

    def finish_response(self, stream):
        headers, end = self.pending.pop(stream)
        body = bytes(self.bodies.pop(stream, b""))
        self.report(stream, body)
        import gzip, zlib
        from mitmproxy.net import encoding
        h = dict(headers)
        request = dict(self.headers[True].get(stream, []))
        body = robux_display.process_response(self.session, request.get(':path', ''), request.get(':method', 'GET'),
            h.get(':status'), headers, body)
        enc = h.get("content-encoding", "identity")
        preview=getattr(self.session,'clothing_preview',None)
        if preview:
            changed=preview.rewrite(self.session.host,request.get(':path',''),h.get(':status'),headers,body)
            if changed is not None:headers,body=changed
            return self.response_frames(stream,headers,body)
        mock = self.mock_streams.get(stream)
        if mock:
            try:
                fields = json.loads(bytes(self.request_bodies.get(stream, b"{}")) or b"{}")
                if not isinstance(fields, dict):
                    fields = {}
            except (ValueError, UnicodeError):
                fields = {}
            inventory=getattr(self.session,'inventory',None)
            account_conflict=bool(mock.get('userId') is not None and inventory and
                str(inventory.data.get('activeUserId'))!=str(mock['userId']))
            if account_conflict:
                result={'errors':[{'code':0,'message':'Account changed while the local update was pending; please retry.'}]}
            elif mock.get('kind')=='outfit':
                result=local_outfits.handle(self.session.inventory,mock['method'],mock['path'],fields)
            elif mock.get('kind') == 'avatar':
                try:baseline = json.loads(encoding.decode(body, enc))
                except (ValueError,UnicodeError):baseline=None
                avatar_status,result=local_avatar_result(self.session.inventory,mock['path'],fields,baseline,mock.get('userId'))
            else:
                purchase_status,result = local_purchase_response(
                    self.session,mock['path'],bytes(self.request_bodies.get(stream,b'{}')))
            body = json.dumps(result, separators=(",", ":")).encode()
            headers = [(":status", '409' if account_conflict else str(avatar_status) if mock.get('kind')=='avatar' else str(purchase_status) if mock.get('kind')=='purchase' else "200"), ("content-type", "application/json"),
                       ("content-length", str(len(body))), ("cache-control", "no-store"),
                       ("x-local-simulation", "true")]
            self.session.output.mkdir(parents=True, exist_ok=True)
            if mock.get('kind') not in ('avatar','outfit'):
                (self.session.output / "mock-purchase-response.json").write_text(json.dumps(result, indent=2))
                (self.session.output / "mock-purchase-request.json").write_text(json.dumps(mock, indent=2))
            print("[MOCK RESPONSE SENT] local simulated purchase; original request was blocked", flush=True)
            result_frame = frame(1, 4, stream, self.encoder.encode(headers))
            return result_frame + frame(0, 1, stream, body)
        try:
            plain = encoding.decode(body, enc) if body else b""
            request=dict(self.headers[True].get(stream,[]))
            inventory=getattr(self.session,'inventory',None)
            portrait=local_headshots.image_payload(inventory,self.session.host,request.get(':path','')) if inventory and request.get(':method','GET')=='GET' else None
            modal=inventory.startup_modal_preview(self.session.host,request.get(':path',''),
                request.get(':method','GET'),h.get(':status'),plain) if inventory else None
            page_preview=getattr(self.session,'page_preview',False) and cosmetic_preview.matches(
                self.session.host,request.get(':path',''),request.get(':method','GET'))
            if portrait is not None:
                headers=[(k,v) for k,v in headers if k not in (':status','content-type','content-length','content-encoding','cache-control')]
                headers=[(':status','200'),('content-type','image/png'),('content-length',str(len(portrait))),('cache-control','no-store')]+headers
                h[':status']='200';parsed=None;body=portrait
            elif modal is not None:
                h[':status']='200'
                headers=[(k,v) for k,v in headers if k not in (':status','content-type','content-length','cache-control')]
                headers=[(':status','200'),('content-type','application/json'),('cache-control','no-store')]+headers
                parsed=modal
                body=encoding.encode(json.dumps(modal,separators=(',',':')).encode(),enc)
                headers.append(('content-length',str(len(body))))
            elif page_preview:
                changed=cosmetic_preview.rewrite(self.session.host,request.get(':path',''),h.get(':status'),headers,
                    plain,request.get(':method','GET'))
                body=encoding.encode(changed,enc)
                parsed=None
            else:parsed = json.loads(plain)
            if page_preview:
                headers=cosmetic_preview.rewrite_headers(
                    self.session.host,request.get(':path',''),headers,request.get(':method','GET'))
            inventory = getattr(self.session, 'inventory', None)
            if portrait is None and not page_preview and inventory and h.get(':status') == '200':
                request = dict(self.headers[True].get(stream, []))
                parsed = inventory.merge(self.session.host, request.get(':path', ''), parsed)
                body = encoding.encode(json.dumps(parsed, separators=(',', ':')).encode(), enc)
        except Exception as e:
            print(f"[BODY UNCHANGED] {type(e).__name__}: {e}", flush=True)
        headers = [(k, str(len(body)) if k == "content-length" else v) for k,v in headers if k not in ("etag", "content-md5", "digest")]
        inventory=getattr(self.session,'inventory',None)
        request=dict(self.headers[True].get(stream,[]))
        if (robux_display.balance_route(self.session.host, request.get(':path',''), request.get(':method','GET')) or
                local_avatar_read(self.session,request.get(':path',''),request.get(':method','GET')) or
                inventory and (inventory.inventory_route(self.session.host,request.get(':path','')) or
                self.session.host=='thumbnails.roblox.com') or
                getattr(self.session,'page_preview',False) and cosmetic_preview.matches(
                    self.session.host,request.get(':path',''),request.get(':method','GET'))):
            headers=[(k,v) for k,v in headers if k not in ('cache-control','expires','last-modified')]
            headers.append(('cache-control','no-store'))
        return self.response_frames(stream,headers,body)

    def response_frames(self,stream,headers,body):
        result = frame(1, 4 | (1 if not body else 0), stream, self.encoder.encode(headers))
        for pos in range(0, len(body), 16000):
            chunk = body[pos:pos+16000]
            result += frame(0, 1 if pos + len(chunk) == len(body) else 0, stream, chunk)
        return result


class Session:
    def __init__(self, hello, keys, output, balance, edit, simulate_purchases=False, capture_purchases=False, inventory=None):
        self.random = hello.raw_bytes(False)[2:34].hex()
        self.keys, self.output, self.balance, self.edit = keys, output, balance, edit
        self.host = hello.sni
        self.simulate_purchases = simulate_purchases
        self.capture_purchases = capture_purchases
        self.inventory = inventory
        self.cipher = None
        self.modified = 0
        self.http = HTTP2(self)
        self.directions = {True: RecordDirection(self, True), False: RecordDirection(self, False)}

    def server_hello(self, data):
        if len(data) > 40 and data[0] == 2:
            body = data[4:]
            pos = 35 + body[34]
            self.cipher = int.from_bytes(body[pos:pos+2], "big")
            print(f"[TLS CIPHER] {self.cipher:#x}", flush=True)


class Relay:
    def __init__(self, args):
        self.keys = Keys(args.keys)
        self.output = Path(args.output)
        self.balance, self.edit = args.balance, args.edit
        settings = robux_display.DisplaySettings()
        if self.edit and args.balance is not None:
            settings.apply(True, args.balance)
        self.balance_display = robux_display.BalanceDisplay(settings)
        self.simulate_purchases = args.simulate_purchases
        self.capture_purchases = args.capture_purchases
        self.inventory = LocalInventory(diagnostics_root() / 'local-inventory.json') if args.simulate_inventory or getattr(args,'observe_avatar',False) else None
        self.wallet_user = None
        self.wallet_prepared_users = set()
        if self.inventory and args.simulate_purchases:
            # Never initialize from a cached identity belonging to an old relay.
            self.balance_display.on_identity = self.prepare_native_wallet
        self.sessions = {}
        self.capture_avatar_assets = getattr(args,'capture_avatar_assets',False)
        self.clothing_preview=(ClothingPreview(diagnostics_root(),avatar_asset_capture.RESOLVED_LOCATIONS)
                               if getattr(args,'local_clothing_preview',False) else None)
        avatar_asset_capture.NEED_RESOURCE_LOCATIONS=self.clothing_preview is not None
        avatar_asset_capture.PORTRAIT_ONLY=getattr(args,'headshot_assets_only',False)
        self.game_capture = GameCapture(diagnostics_root() / 'game-udp') if getattr(args, 'capture_game_udp', False) else None
        self.game_skins=GameSkinRelay() if getattr(args,'local_game_skins',False) else None
        self.webview_task=None
        self.webview_pids=set()
        self.connection_processes={}

    def prepare_native_wallet(self, user_id):
        self.wallet_user = None
        if user_id is None:
            return
        from xmodz_services import XmodzLocalService
        try:
            service = XmodzLocalService(inventory_path=self.inventory.path)
            service.link_local_spending_balance(observed_user_id=user_id)
            if self.balance is not None and user_id not in self.wallet_prepared_users:
                service.set_custom_robux_display(True, self.balance, 'wallet')
            with self.inventory._lock:
                self.inventory._sync_state()
            self.wallet_prepared_users.add(user_id)
            self.wallet_user = user_id
            print('[LOCAL WALLET READY] Current authenticated account linked; balance_source=wallet; local simulation only', flush=True)
        except (OSError, ValueError):
            print('[LOCAL WALLET UNAVAILABLE] Local purchases remain blocked; check wallet configuration', flush=True)

    async def running(self):
        if self.edit and self.inventory:local_headshots.start_worker()
        self.webview_task=asyncio.create_task(self.watch_webviews())
        print(f"[READY] Session-key relay; edit={self.edit}; mock_purchases={self.simulate_purchases}; capture_purchases={self.capture_purchases}; local_inventory={self.inventory is not None}; balance_source={self.balance_display.settings.read().get('source', 'fixed')}; asset_capture={getattr(self,'capture_avatar_assets',False)}",flush=True)

    def done(self):
        if self.webview_task:self.webview_task.cancel()

    async def watch_webviews(self):
        from mitmproxy.proxy.mode_servers import LocalRedirectorInstance
        from roblox_webview_processes import find_webviews
        previous=None
        while True:
            try:
                pids=find_webviews() if cosmetic_preview.enabled() else []
                self.webview_pids=set(pids)
                spec=','.join([PLAYER_PROCESS]+[str(pid) for pid in pids]+['!'+str(os.getpid())])
                server=LocalRedirectorInstance._server
                if server is not None and spec!=previous:
                    server.set_intercept(spec);previous=spec
                    print(f'[LOCAL PAGE PREVIEW] Following {len(pids)} Roblox-owned WebView processes',flush=True)
            except Exception as error:
                print(f'[LOCAL PAGE PREVIEW] WebView discovery deferred: {type(error).__name__}',flush=True)
            await asyncio.sleep(0.2)

    def next_layer(self, data):
        key=(data.context.client.transport_protocol,tuple(data.context.client.peername))
        process=getattr(self,'connection_processes',{}).get(key,{})
        webview_client=str(process.get('name','')).replace('\\','/').rsplit('/',1)[-1].casefold()=='msedgewebview2.exe'
        if webview_client and data.context.client.transport_protocol=='udp':return
        if (self.game_capture or self.game_skins) and data.context.client.transport_protocol == 'udp':
            address=data.context.server.address
            if address and address[1] in (53,5353):return
            data.layer = UDPLayer(data.context)
            return
        raw = data.data_client()
        if not raw or raw[0] != 22:
            return
        try:
            hello = parse_client_hello(raw)
        except ValueError:
            return
        hosts = {"economy.roblox.com", "users.roblox.com"}
        if self.simulate_purchases or self.capture_purchases or self.inventory:
            hosts.add("apis.roblox.com")
        if self.inventory:
            hosts.update({'inventory.roblox.com', 'catalog.roblox.com', 'users.roblox.com', 'avatar.roblox.com'})
            if local_headshots.enabled():hosts.add('thumbnails.roblox.com')
        collect_assets=self.capture_avatar_assets and (not avatar_asset_capture.PORTRAIT_ONLY or not local_headshots.ready())
        asset_host=bool(hello and collect_assets and hello.sni in ('assetdelivery.roblox.com','assetgame.roblox.com'))
        join_host=bool(hello and self.capture_avatar_assets and hello.sni=='gamejoin.roblox.com')
        page_host=bool(hello and cosmetic_preview.enabled() and hello.sni in cosmetic_preview.HOSTS)
        # Embedded-browser traffic is only handled for the HTML frontend. API,
        # billing, eligibility and unrelated hosts retain their original bytes.
        if webview_client and not page_host:return
        if page_host:hosts.add(hello.sni)
        if asset_host:
            hosts.add(hello.sni)
        if join_host:
            hosts.add(hello.sni)
        if hello and hello.sni in hosts:
            data.context.server.address = (hello.sni, 443)
            session=Session(hello, self.keys, self.output, self.balance,
                            False if join_host else bool(getattr(self,'clothing_preview',None)) if asset_host else self.edit,
                            False if asset_host or page_host or join_host else self.simulate_purchases,
                            False if page_host or join_host else self.capture_purchases,
                            None if asset_host or page_host or join_host else self.inventory)
            session.page_preview=page_host
            session.balance_display = getattr(self, 'balance_display', None)
            session.native_wallet = self if self.inventory and self.simulate_purchases and not join_host else None
            session.capture_avatar_assets=asset_host or join_host
            session.clothing_preview=getattr(self,'clothing_preview',None) if asset_host else None
            self.sessions[data.context.client.id]=session
            data.layer = TCPLayer(data.context)
            print(f"[RELAY] {hello.sni}; original server certificate retained", flush=True)

    def tcp_message(self, flow):
        msg = flow.messages[-1]
        session = self.sessions.get(flow.client_conn.id)
        if session:
            try:
                processed = session.directions[msg.from_client].feed(msg.content)
                if session.edit:
                    msg.content = processed
            except Exception as e:
                print(f"[RELAY ERROR] {type(e).__name__}: {e}", flush=True)
                if session.edit:
                    flow.kill()
                # Release parser buffers and session key references in either
                # mode. Passive capture failures leave the connection unchanged.
                self.sessions.pop(flow.client_conn.id, None)
        flow.messages.clear()

    def tcp_end(self,flow):
        self.sessions.pop(flow.client_conn.id,None)

    def tcp_error(self,flow):
        self.sessions.pop(flow.client_conn.id,None)

    def udp_message(self, flow):
        if flow.messages and (self.game_capture or self.game_skins):
            try:
                if self.game_capture:
                    peer=getattr(flow.client_conn,'peername',None)
                    process=getattr(self,'connection_processes',{}).get(('udp',tuple(peer)),{}) if peer else {}
                    self.game_capture.record(flow, flow.messages[-1], process_id=process.get('pid'))
                if self.game_skins:
                    message=flow.messages[-1]
                    message.content=self.game_skins.process(flow,message)
            except Exception as error:
                if self.game_capture:self.game_capture.disabled = True
                print(f'[GAME CAPTURE ERROR] {type(error).__name__}; forwarding continues unchanged', flush=True)
            finally:
                flow.messages.clear()

    def server_connect_error(self, data):
        print(f"[CONNECT ERROR] {data.server.address}: {data.server.error}", flush=True)


def proxy_mode(args):
    """local: per-process redirector (captures TCP and UDP). regular: an explicit
    HTTPS proxy the Player is pointed at with https_proxy, so only its CONNECT
    tunnels pass through and UDP (STUN probes, game traffic) stays direct."""
    port=getattr(args,'proxy_port',None)
    if port:return f"regular@127.0.0.1:{port}"
    return f"local:{PLAYER_PROCESS}"



async def main(args):
    opts = Options(mode=[proxy_mode(args)], ignore_hosts=[".*"], show_ignored_hosts=True)
    master = DumpMaster(opts, with_termlog=True, with_dumper=False)
    startup_errors=master.addons.get('errorcheck')
    if startup_errors:startup_errors.repeat_errors_on_stderr=True
    master.options.update(connection_strategy="lazy", termlog_verbosity="warn")
    relay=Relay(args)
    from mitmproxy.proxy.mode_servers import LocalRedirectorInstance
    original_handler=LocalRedirectorInstance.redirector_handle_stream
    async def scoped_stream_handler(cls,stream):
        key=(stream.get_extra_info('transport_protocol'),tuple(stream.get_extra_info('peername')))
        relay.connection_processes[key]={'pid':stream.get_extra_info('pid'),
                                         'name':stream.get_extra_info('process_name')}
        try:await original_handler(stream)
        finally:relay.connection_processes.pop(key,None)
    LocalRedirectorInstance.redirector_handle_stream=classmethod(scoped_stream_handler)
    master.addons.add(relay)
    try:
        await master.run()
    finally:
        LocalRedirectorInstance.redirector_handle_stream=original_handler


def configure_simulation_modes(args):
    args.headshot_assets_only=False
    if args.local_game_skins:
        args.simulate_inventory=True
        args.capture_game_udp=True
        args.capture_avatar_assets=True
    if args.local_clothing_preview:
        args.simulate_inventory=True
        args.capture_avatar_assets=True
    if args.simulate_inventory:
        # Native inventory/equip uses the client's normal asset downloads.
        # Extra model collection is needed only for explicit rendering tools.
        if local_headshots.enabled() and not local_headshots.bust_enabled():
            args.headshot_assets_only=not args.capture_avatar_assets
            args.capture_avatar_assets=True
        args.simulate_purchases=True
    if args.simulate_purchases:args.edit=True
    return args


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--keys", default=str(diagnostics_root() / 'roblox-tls.keys'))
    parser.add_argument("--output", default=str(diagnostics_root() / 'decrypted-currency'))
    parser.add_argument("--balance", type=robux_display.validate_amount, default=None,
                        help='enable and persist Custom Robux Display; omitted uses saved display settings')
    parser.add_argument("--edit", action="store_true")
    parser.add_argument("--proxy-port", type=int, help="optional loopback HTTPS proxy port")
    parser.add_argument("--local-clothing-preview", action="store_true", help="experimental classic-clothing image preview")
    parser.add_argument("--simulate-purchases", action="store_true", help="block purchase mutations and return local mock success")
    parser.add_argument("--capture-purchases", action="store_true", help="pass traffic unchanged and save genuine purchase responses")
    parser.add_argument('--simulate-inventory', action='store_true', help='display account-scoped mock purchases in local inventory responses')
    parser.add_argument('--observe-avatar',action='store_true',help='observe real avatar responses without editing traffic')
    parser.add_argument('--capture-game-udp', action='store_true', help='passively save a bounded sample of encrypted game datagrams')
    parser.add_argument('--capture-avatar-assets', action='store_true', help='passively save models for the two selected local accessories')
    parser.add_argument('--local-game-skins', action='store_true', help='enable an explicitly armed receive-only diagnostic accessory plan')
    args = parser.parse_args()
    if args.capture_purchases and (args.edit or args.simulate_purchases or args.simulate_inventory or args.local_game_skins or args.local_clothing_preview):
        parser.error('--capture-purchases cannot be combined with response editing or mock purchases')
    if args.observe_avatar and (args.edit or args.simulate_purchases or args.simulate_inventory or args.local_game_skins or args.local_clothing_preview):
        parser.error('--observe-avatar cannot be combined with response editing or simulation')
    configure_simulation_modes(args)
    import logging
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    asyncio.run(main(args))
