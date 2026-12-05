"""Persistent, authenticated localhost bridge to one owned Studio sync helper.

Only validated avatar descriptions cross this loopback endpoint. The Studio
helper uses the existing dedicated store; it never saves an account avatar.
"""
import collections
import copy
import hmac
import http.server
import json
from pathlib import Path
import secrets
import subprocess
import threading
import time
import urllib.parse
import psutil

import owned_outfit_sync as sync
from atomic_game_plan import publish
from prepare_owned_game_preview import literal


class Bridge:
    def __init__(self, serve=True):
        self.token = secrets.token_urlsafe(32)
        self.condition = threading.Condition()
        self.latest = None
        self.issued = {}
        self.receipts = collections.deque()
        self.accepted = set()
        self.last_seen = time.monotonic()
        self.closed = False
        bridge = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, code, payload):
                body = json.dumps(payload, separators=(',', ':'), allow_nan=False).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def authorized(self):
                valid = (self.client_address[0] == '127.0.0.1'
                         and self.headers.get('Host') == f'127.0.0.1:{bridge.server.server_port}'
                         and hmac.compare_digest(self.headers.get('X-Outfit-Token', '').encode(), bridge.token.encode()))
                if not valid:
                    self.reply(403, {'error': 'Unauthorized'})
                return valid

            def do_GET(self):
                if not self.authorized():
                    return
                url = urllib.parse.urlparse(self.path)
                if url.path != '/next':
                    self.reply(404, {'error': 'Unknown route'}); return
                try:
                    after = int(urllib.parse.parse_qs(url.query).get('after', ['0'])[0])
                    if not 0 <= after < 2**53:
                        raise ValueError()
                except ValueError:
                    self.reply(400, {'error': 'Invalid revision'}); return
                self.reply(200, bridge.next(after, timeout=5))

            def do_POST(self):
                if not self.authorized():
                    return
                if self.path != '/receipt':
                    self.reply(404, {'error': 'Unknown route'}); return
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                    if not 0 < size <= 8192:
                        self.reply(413, {'error': 'Receipt size invalid'}); return
                    value = json.loads(self.rfile.read(size))
                    bridge.accept(value)
                except (ValueError, TypeError, KeyError):
                    self.reply(400, {'error': 'Receipt does not match an issued selection'}); return
                self.reply(200, {'accepted': True})

        self.handler = Handler
        self.server = self.thread = None
        if serve:
            self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            self.server.daemon_threads = True
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server.server_port}'

    def offer(self, config):
        with self.condition:
            revision = max(time.time_ns() // 1000, (self.latest or {}).get('revision', 0) + 1)
            value = dict(copy.deepcopy(config), revision=revision)
            self.latest = value
            self.condition.notify_all()
            return revision

    def pause(self):
        with self.condition:
            self.latest = None
            self.condition.notify_all()

    def next(self, after, timeout):
        with self.condition:
            self.last_seen = time.monotonic()
            self.condition.wait_for(lambda: self.closed or self.latest and self.latest['revision'] > after, timeout)
            if self.closed:
                return {'stop': True}
            if self.latest and self.latest['revision'] > after:
                value = copy.deepcopy(self.latest)
                self.issued[value['revision']] = value
                # Keep in-flight receipts bounded; never accept an unissued revision.
                while len(self.issued) > 16:
                    self.issued.pop(next(iter(self.issued)))
                return {'selection': value}
            return {'idle': True}

    def accept(self, receipt):
        if not isinstance(receipt, dict):
            raise ValueError('Invalid receipt')
        revision = receipt.get('revision')
        if type(revision) is not int:
            raise ValueError('Invalid revision')
        with self.condition:
            value = self.issued.get(revision)
            if not value or receipt.get('fingerprint') != value['fingerprint']:
                raise ValueError('Unissued selection')
            if (receipt.get('scope') != 'owned_outfit_sync_write' or receipt.get('verified') is not True
                    or receipt.get('accountAvatarSaved') is not False or receipt.get('placePublished') is not False):
                raise ValueError('Unverified receipt')
            for field in ('committedAtUnixMs', 'verifiedAtUnixMs'):
                number = receipt.get(field)
                if type(number) not in (int, float) or not 0 < number < 2**53:
                    raise ValueError('Invalid receipt time')
            self.last_seen = time.monotonic()
            if revision in self.accepted:
                return
            self.accepted.add(revision)
            self.accepted.intersection_update(self.issued)
            self.receipts.append((copy.deepcopy(receipt), copy.deepcopy(value)))

    def take_receipts(self):
        with self.condition:
            values = list(self.receipts); self.receipts.clear(); return values

    def close(self):
        with self.condition:
            self.closed = True; self.condition.notify_all()
        if self.server:
            self.server.shutdown(); self.server.server_close(); self.thread.join(2)


def worker_source(target, bridge):
    # Payloads are data only; descriptions are validated again by the game.
    # HttpEnabled is restored before this helper exits; never publish this model.
    return '''local http=game:GetService("HttpService")
local target=http:JSONDecode(__TARGET__)
assert(game:GetService("RunService"):IsStudio(),"Studio required")
assert(game.PlaceId==target.placeId and game.GameId==target.universeId,"Wrong experience")
assert(game.CreatorType==Enum.CreatorType.User and game.CreatorId==target.userId,"Wrong creator")
assert(game:GetService("StudioService"):GetUserId()==target.userId,"Wrong Studio account")
local base,token=__URL__,__TOKEN__
local selectionModule=(function()
__VALIDATOR__
end)()
local store=game:GetService("DataStoreService"):GetDataStore("LocalOutfitSync_v1")
local key="Owner_"..tostring(target.userId)
local after,failures=0,0
local previousHttpEnabled=http.HttpEnabled
print("OWNED_OUTFIT_PERSISTENT_CONTEXT "..http:JSONEncode({httpEnabledBefore=previousHttpEnabled,published=false}))
local loopOk=pcall(function()
http.HttpEnabled=true
local function request(path,method,value)
 local options={Url=base..path,Method=method,Headers={["X-Outfit-Token"]=token}}
 if value then options.Headers["Content-Type"]="application/json";options.Body=http:JSONEncode(value) end
 local response=http:RequestAsync(options)
 assert(response.Success,"Local bridge unavailable")
 return http:JSONDecode(response.Body)
end
print("OWNED_OUTFIT_PERSISTENT_READY")
while failures<6 do
 local ok=pcall(function()
  local message=request("/next?after="..string.format("%.0f",after),"GET")
  if message.stop then after=-1;return end
  if not message.selection then return end
  local incoming=message.selection
  selectionModule.validate(incoming,target.userId)
  assert(incoming.formatVersion==1 and incoming.revision>after,"Invalid update")
  store:UpdateAsync(key,function(previous)
   if type(previous)=="table" and type(previous.revision)=="number" and previous.revision>incoming.revision then return nil end
   return incoming
  end)
  local committed=DateTime.now().UnixTimestampMillis
  local options=Instance.new("DataStoreGetOptions");options.UseCache=false
  local verified=store:GetAsync(key,options);options:Destroy()
  assert(type(verified)=="table" and verified.fingerprint==incoming.fingerprint and verified.revision==incoming.revision,"Update not confirmed")
  local receipt={scope="owned_outfit_sync_write",verified=true,fingerprint=incoming.fingerprint,revision=incoming.revision,
   selectedAssetCount=incoming.selectedAssetCount,accountAvatarSaved=false,placePublished=false,
   committedAtUnixMs=committed,verifiedAtUnixMs=DateTime.now().UnixTimestampMillis}
  local posted=false
  for attempt=1,3 do
   posted=pcall(function() request("/receipt","POST",receipt) end)
   if posted then break end
   task.wait(.25)
  end
  assert(posted,"Receipt not accepted")
  after=incoming.revision
  print("OWNED_OUTFIT_PERSISTENT_STORED")
 end)
 if after==-1 then break end
 if ok then failures=0 else failures+=1;task.wait(1) end
end
end)
http.HttpEnabled=previousHttpEnabled
print("OWNED_OUTFIT_PERSISTENT_STOPPED "..http:JSONEncode({httpSettingRestored=http.HttpEnabled==previousHttpEnabled,
 loopCompleted=loopOk,published=false,accountWrites=false}))
'''.replace('__TARGET__', literal(json.dumps(target, separators=(',', ':')))).replace(
        '__URL__', literal(bridge.url)).replace('__TOKEN__', literal(bridge.token)).replace(
        '__VALIDATOR__', (sync.ROOT/'studio/LocalAvatarSelection.luau').read_text())


class StudioWorker:
    def __init__(self, target, bridge, root):
        self.process = None
        self.target = dict(target)
        self.output = sync.data_root(root)/'owned-game-sync/persistent'
        self.output.mkdir(parents=True, exist_ok=True, mode=0o700); self.output.chmod(0o700)
        self.script = self.output/'PersistentSyncCLI.luau'
        self.script.write_text(worker_source(target, bridge)); self.script.chmod(0o600)
        command = sync.studio_command(root, target, self.script.resolve(), (self.output/'studio-output.log').resolve())
        with (self.output/'studio-stdout.log').open('w') as stdout, (self.output/'studio-stderr.log').open('w') as stderr:
            self.process = subprocess.Popen(command, cwd=root, stdout=stdout, stderr=stderr,
                                            stdin=subprocess.DEVNULL, **sync.studio_process_options())
        publish(self.output/'job.json', {'pid': self.process.pid, 'mode': 'persistent'})

    def close(self):
        if self.process and self.process.poll() is None:
            # Bridge.close() first delivers the stop message. Allow the current
            # verified write and the Lua settings-restoration code to finish.
            try: self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try: self.process.wait(5)
                except subprocess.TimeoutExpired: self.process.kill(); self.process.wait(5)
        # The endpoint token is disposable and valid only for this process run.
        self.script.unlink(missing_ok=True)


def editor_open(target):
    """Avoid repeatedly reopening a cloud session while its owner edits it."""
    for process in psutil.process_iter(['name']):
        if str(process.info['name']).lower() not in ('robloxstudio','robloxstudiobeta.exe'):
            continue
        try:
            args=process.cmdline()
            lowered=[arg.lower() for arg in args]
            if '--task' not in lowered:
                return True
            task=lowered[lowered.index('--task')+1]
            if task in ('editplace','editfile'):
                # Any interactive editor is preserved rather than reused as a worker.
                return True
        except (psutil.NoSuchProcess,psutil.AccessDenied,IndexError):
            continue
    return False


def watch(root=sync.ROOT, debounce=.25):
    root=Path(root); bridge=Bridge(); worker=None
    pending=None; offered=None; stable_since=0; failed_until=0; last_heartbeat=0
    sync.status(root,'waiting_for_selection',worker_mode='persistent')
    try:
        while True:
            if sync.stop_requested(root):
                break
            now=time.monotonic()
            try:
                target,config=sync.selection(root);fingerprint=config['fingerprint']
                if worker and worker.target != target:
                    bridge.close(); worker.close()
                    bridge=Bridge(); worker=None; offered=None
                if fingerprint!=pending:
                    pending=fingerprint;stable_since=now
                for receipt,value in bridge.take_receipts():
                    publish(sync.data_root(root)/'owned-game-sync/last-verified-selection.json',value)
                    publish(sync.data_root(root)/'owned-game-sync/persistent/last-receipt.json',receipt)
                    if value['fingerprint']==fingerprint:
                        sync.status(root,'stored',worker_mode='persistent',fingerprint=fingerprint,
                                    revision=receipt['revision'],selected_asset_count=config['selectedAssetCount'],
                                    committed_at_unix_ms=receipt['committedAtUnixMs'],verified_at_unix_ms=receipt['verifiedAtUnixMs'])
                        print('[OUTFIT SYNC] Exact selection confirmed by persistent helper',flush=True)
                if worker and (worker.process.poll() is not None or now-bridge.last_seen>35):
                    worker.close();worker=None;offered=None;failed_until=now+2
                    sync.status(root,'sync_failed',worker_mode='persistent',error='Studio helper disconnected; retrying')
                if now>=failed_until and now-stable_since>=debounce:
                    if not worker:
                        if editor_open(target):
                            sync.status(root,'waiting_for_editor',worker_mode='persistent',fingerprint=fingerprint)
                            time.sleep(.5)
                            continue
                        worker=StudioWorker(target,bridge,root);bridge.last_seen=now;offered=None
                    if offered!=fingerprint:
                        revision=bridge.offer(config);offered=fingerprint
                        sync.status(root,'uploading',worker_mode='persistent',fingerprint=fingerprint,revision=revision,
                                    selected_asset_count=config['selectedAssetCount'])
                if now-last_heartbeat>=5:
                    path=sync.data_root(root)/'owned-game-sync/status.json'
                    state=json.loads(path.read_text());state['observed_at']=time.time();publish(path,state);last_heartbeat=now
            except (ValueError,OSError,RuntimeError) as error:
                bridge.pause();offered=None
                sync.status(root,'sync_failed',worker_mode='persistent',error=type(error).__name__+': '+str(error)[:160])
                failed_until=now+2
            time.sleep(.25)
    finally:
        bridge.close()
        if worker:worker.close()
        sync.status(root,'stopped',worker_mode='persistent')
