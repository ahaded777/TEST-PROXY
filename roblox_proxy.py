"""
Roblox HTTP(S) capture proxy (MITM) built on mitmproxy.

Usage:
    pip install -r requirements.txt
    python roblox_proxy.py                 # capture Roblox traffic on 127.0.0.1:8080
    python roblox_proxy.py --all           # decrypt/log every host, not just Roblox
    python roblox_proxy.py --no-system-proxy --port 8888
    python roblox_proxy.py --no-redact     # keep .ROBLOSECURITY / auth headers in the log

What it does on start:
  1. Starts mitmproxy (generates a CA in ~/.mitmproxy on first run).
  2. Appends that CA to every Roblox install's ssl/cacert.pem
     (Roblox ships its own CA bundle and ignores the Windows cert store).
  3. Points the Windows system proxy at this proxy; restores it on exit (Ctrl+C).

Captured flows are printed and appended to captures/<timestamp>.jsonl.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import ctypes
import glob
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from mitmproxy import http
    from mitmproxy.options import Options
    from mitmproxy.proxy.layers.tls import parse_client_hello
    from mitmproxy.tools.dump import DumpMaster
except ImportError:
    sys.exit("mitmproxy is not installed. Run: pip install -r requirements.txt")

ROBLOX_HOST_RE = r"(^|\.)(roblox\.com|rbxcdn\.com|rbx\.com|robloxlabs\.com|roblox\.cn)(:\d+)?$"
MAX_BODY = 64 * 1024  # bytes of body kept per request/response in the log
SENSITIVE_HEADERS = {"cookie", "set-cookie", "authorization", "x-csrf-token", "roblox-session-id"}


# --------------------------------------------------------------------------- #
# Roblox CA bundle patching
# --------------------------------------------------------------------------- #
def roblox_cacert_files() -> list[Path]:
    local = os.environ.get("LOCALAPPDATA", "")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    patterns = [
        os.path.join(local, "Roblox", "Versions", "*", "ssl", "cacert.pem"),
        os.path.join(local, "Bloxstrap", "Versions", "*", "ssl", "cacert.pem"),
        os.path.join(local, "Fishstrap", "Versions", "*", "ssl", "cacert.pem"),
        os.path.join(pf86, "Roblox", "Versions", "*", "ssl", "cacert.pem"),
        os.path.join(pf, "Roblox", "Versions", "*", "ssl", "cacert.pem"),
    ]
    found: list[Path] = []
    for p in patterns:
        found.extend(Path(f) for f in glob.glob(p))
    return found


def install_ca_into_roblox(confdir: Path) -> None:
    ca_path = confdir / "mitmproxy-ca-cert.pem"
    if not ca_path.exists():
        print(f"[!] CA not found at {ca_path}; skipping Roblox cert install")
        return
    ca_pem = ca_path.read_text().strip()
    files = roblox_cacert_files()
    if not files:
        print("[!] No Roblox install found (looked for Versions/*/ssl/cacert.pem).")
        return
    for f in files:
        try:
            content = f.read_text(errors="ignore")
            if ca_pem in content:
                print(f"[=] CA already present: {f}")
                continue
            with f.open("a", newline="\n") as fh:
                fh.write("\n\n# mitmproxy CA (added by roblox_proxy.py)\n" + ca_pem + "\n")
            print(f"[+] CA installed: {f}")
        except PermissionError:
            print(f"[!] Permission denied (run as admin?): {f}")


# --------------------------------------------------------------------------- #
# Windows system proxy
# --------------------------------------------------------------------------- #
class WindowsProxy:
    KEY = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"

    def __init__(self) -> None:
        self.saved: dict[str, object] | None = None

    @staticmethod
    def _refresh() -> None:
        wininet = ctypes.windll.wininet
        wininet.InternetSetOptionW(0, 39, 0, 0)  # INTERNET_OPTION_SETTINGS_CHANGED
        wininet.InternetSetOptionW(0, 37, 0, 0)  # INTERNET_OPTION_REFRESH

    def enable(self, host: str, port: int) -> None:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.KEY, 0, winreg.KEY_ALL_ACCESS) as k:
            self.saved = {}
            for name in ("ProxyEnable", "ProxyServer", "ProxyOverride"):
                try:
                    self.saved[name] = winreg.QueryValueEx(k, name)
                except FileNotFoundError:
                    self.saved[name] = None
            winreg.SetValueEx(k, "ProxyEnable", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, f"{host}:{port}")
            winreg.SetValueEx(k, "ProxyOverride", 0, winreg.REG_SZ, "<local>")
        self._refresh()
        print(f"[+] Windows system proxy -> {host}:{port}")

    def restore(self) -> None:
        if self.saved is None:
            return
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.KEY, 0, winreg.KEY_ALL_ACCESS) as k:
            for name, val in self.saved.items():
                if val is None:
                    try:
                        winreg.DeleteValue(k, name)
                    except FileNotFoundError:
                        pass
                else:
                    winreg.SetValueEx(k, name, 0, val[1], val[0])
        self._refresh()
        self.saved = None
        print("[+] Windows system proxy restored")


# --------------------------------------------------------------------------- #
# Capture addon
# --------------------------------------------------------------------------- #
def _body(raw: bytes | None, content_type: str) -> dict:
    if not raw:
        return {"size": 0}
    out: dict = {"size": len(raw), "truncated": len(raw) > MAX_BODY}
    chunk = raw[:MAX_BODY]
    textual = any(t in content_type.lower() for t in ("json", "text", "xml", "javascript", "x-www-form"))
    if textual:
        out["text"] = chunk.decode("utf-8", errors="replace")
    else:
        try:
            out["text"] = chunk.decode("utf-8")
        except UnicodeDecodeError:
            out["base64"] = base64.b64encode(chunk).decode()
    return out


class RobloxCapture:
    COLORS = {2: "\033[32m", 3: "\033[36m", 4: "\033[33m", 5: "\033[31m"}

    def __init__(self, out_file: Path, redact: bool, confdir: Path, patch_roblox: bool, verbose: bool,
                 passthrough: bool = False):
        self.passthrough = passthrough
        self._streams: dict[str, dict] = {}
        self._flusher_task = None
        self.find: str | None = None
        self.out_file = out_file
        self.redact = redact
        self.confdir = confdir
        self.patch_roblox = patch_roblox
        self.verbose = verbose
        self.count = 0
        out_file.parent.mkdir(parents=True, exist_ok=True)
        self.fh = out_file.open("a", encoding="utf-8")

    def running(self) -> None:
        # CA exists by now (created when mitmproxy configured TLS).
        if self.patch_roblox:
            install_ca_into_roblox(self.confdir)
        if self.passthrough:
            self._flusher_task = asyncio.get_running_loop().create_task(self._burst_flusher())
        print(f"[+] Logging to {self.out_file}")
        print("[+] Start (or restart) Roblox now. Ctrl+C to stop.\n")

    def _headers(self, headers) -> dict:
        result: dict[str, str] = {}
        for k, v in headers.items(multi=True):
            if self.redact and k.lower() in SENSITIVE_HEADERS:
                v = re.sub(r"(\.ROBLOSECURITY=)[^;]+", r"\1<redacted>", v)
                if ".ROBLOSECURITY" not in v:
                    v = "<redacted>"
            result[k] = v if k not in result else result[k] + ", " + v
        return result

    fake_robux: int | None = None
    resolve_currency_host: bool = False
    CURRENCY_RE = re.compile(r"^/+v1/users/\d+/currency/?$")

    def server_connect(self, data) -> None:
        # Local capture preserves the app's destination IP. Resolve the currency
        # hostname instead: the captured IP may be unreachable from this process.
        if (self.resolve_currency_host
                and data.server.transport_protocol == "tcp"
                and data.client.sni == "economy.roblox.com"
                and data.server.address):
            original = data.server.address
            data.server.address = ("economy.roblox.com", original[1])
            data.server.sni = "economy.roblox.com"
            print(f"[CURRENCY ROUTE] {original[0]}:{original[1]} -> economy.roblox.com:{original[1]}")

    def response(self, flow: http.HTTPFlow) -> None:
        if self.fake_robux is not None:
            self._override_currency(flow)
        self._log(flow)

    def _override_currency(self, flow: http.HTTPFlow) -> None:
        # Cosmetic, local-only: rewrites the balance your browser *displays*.
        req, resp = flow.request, flow.response
        if not (req.method == 'GET' and resp and resp.status_code == 200 and req.pretty_host == "economy.roblox.com"
                and self.CURRENCY_RE.match(req.path.split("?")[0])):
            return
        try:
            data = json.loads(resp.get_text(strict=False) or "{}")
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict) or type(data.get('robux')) is not int or data['robux'] < 0:
            return
        from local_robux_display import validate_amount
        validate_amount(self.fake_robux)
        old = data.get("robux")
        data["robux"] = self.fake_robux
        resp.text = json.dumps(data)
        for h in ("etag", "last-modified"):
            resp.headers.pop(h, None)
        resp.headers["cache-control"] = "no-store"
        print(f"\033[33m[MOD]\033[0m robux {old} -> {self.fake_robux}  ({req.path})")

    def _write(self, record: dict) -> None:
        self.fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.fh.flush()

    def tls_clienthello(self, data) -> None:
        # Fires for every TLS connection before any interception happens.
        if not self.passthrough:
            sni = data.client_hello.sni or "?"
            print(f"[TLS ATTEMPT] {sni}")
            self._write({"type": "tls_attempt", "sni": sni,
                         "time": datetime.now().isoformat()})
            if self.resolve_currency_host and sni == "economy.roblox.com":
                server = data.context.server
                if server.address:
                    server.address = (sni, server.address[1])
                    server.sni = sni
                # Fetch the upstream certificate/ALPN before replying to the app.
                data.establish_server_tls_first = True
            return
        data.ignore_connection = True  # forward encrypted bytes untouched
        sni = data.client_hello.sni or "?"
        addr = data.context.server.address
        self.count += 1
        print(f"\033[36mTLS\033[0m {sni:<45} \033[90m{addr[0] if addr else ''}:{addr[1] if addr else ''}\033[0m")
        self._write({"type": "tls", "sni": sni, "server": list(addr) if addr else None,
                     "alpn": [a.decode(errors="replace") for a in data.client_hello.alpn_protocols],
                     "time": datetime.now().isoformat()})

    # ---- encrypted-traffic timing (player / passthrough mode) -------------
    # Connections are not decrypted. We only see encrypted chunks, and we
    # group them into bursts: "app sent N bytes to host at time T".
    BURST_GAP = 0.4  # seconds of silence that end a burst

    def _stream(self, flow) -> dict:
        st = self._streams.get(flow.id)
        if st is None:
            addr = flow.server_conn.address
            st = {"host": None, "server": f"{addr[0]}:{addr[1]}" if addr else "?",
                  "dir": None, "bytes": 0, "chunks": 0, "start": 0.0, "last": 0.0, "n": 0}
            self._streams[flow.id] = st
        return st

    def tcp_message(self, flow) -> None:
        st = self._stream(flow)
        msg = flow.messages[-1]
        if st["host"] is None and msg.from_client:
            try:
                ch = parse_client_hello(msg.content)
            except Exception:
                ch = None
            st["host"] = (ch.sni if ch and ch.sni else None) or st["server"]
            self.count += 1
            print(f"\033[36mNEW\033[0m {datetime.now():%H:%M:%S}    {st['host']:<45} \033[90m{st['server']}\033[0m")
            self._write({"type": "connection", "sni": st["host"], "server": st["server"],
                         "time": datetime.now().isoformat()})
        direction = "sent" if msg.from_client else "received"
        if st["dir"] == direction and msg.timestamp - st["last"] < self.BURST_GAP:
            st["bytes"] += len(msg.content)
            st["chunks"] += 1
            st["last"] = msg.timestamp
        else:
            self._flush_burst(st)
            st.update(dir=direction, bytes=len(msg.content), chunks=1,
                      start=msg.timestamp, last=msg.timestamp)
        flow.messages.clear()  # don't keep encrypted bytes in memory

    def _flush_burst(self, st: dict) -> None:
        if not st["dir"]:
            return
        st["n"] += 1
        handshake = st["n"] <= 2
        arrow = "\033[33m->\033[0m" if st["dir"] == "sent" else "\033[32m<-\033[0m"
        dim = "\033[90m" if handshake else ""
        note = "  (TLS handshake)" if handshake else ""
        print(f"{dim}    {datetime.fromtimestamp(st['start']):%H:%M:%S}\033[0m {arrow} {dim}"
              f"{(st['host'] or st['server']):<45} {st['bytes']:>9,} B{note}\033[0m")
        self._write({"type": "burst", "host": st["host"], "server": st["server"],
                     "direction": st["dir"], "bytes": st["bytes"], "chunks": st["chunks"],
                     "handshake": handshake,
                     "start": datetime.fromtimestamp(st["start"]).isoformat(),
                     "end": datetime.fromtimestamp(st["last"]).isoformat()})
        st["dir"] = None

    def tcp_end(self, flow) -> None:
        st = self._streams.pop(flow.id, None)
        if st:
            self._flush_burst(st)

    tcp_error = tcp_end

    async def _burst_flusher(self) -> None:
        while True:
            await asyncio.sleep(0.25)
            now = time.time()
            for st in list(self._streams.values()):
                if st["dir"] and now - st["last"] >= self.BURST_GAP:
                    self._flush_burst(st)

    def server_connected(self, data) -> None:
        # Log non-TLS-over-TCP connections too (e.g. UDP game server traffic).
        srv = data.server
        if srv.transport_protocol == "udp" and srv.address and srv.address[1] != 53:
            self.count += 1
            print(f"\033[35mUDP\033[0m {srv.address[0]}:{srv.address[1]}  \033[90m(game/server traffic)\033[0m")
            self._write({"type": "udp", "server": list(srv.address), "time": datetime.now().isoformat()})

    def tls_failed_client(self, data) -> None:
        # A failed handshake alone does not establish certificate pinning.
        sni = data.context.client.sni or data.context.server.address
        print(f"\033[31m[TLS FAIL]\033[0m client handshake failed for {sni}: {data.conn.error}")
        self.fh.write(json.dumps({"tls_failed": str(sni), "error": str(data.conn.error),
                                  "time": datetime.now().isoformat()}) + "\n")
        self.fh.flush()

    def tls_failed_server(self, data) -> None:
        server = data.context.server.address
        print(f"[UPSTREAM TLS FAIL] {server}: {data.conn.error}")
        self._write({"type": "tls_failed_server", "server": server,
                     "error": str(data.conn.error), "time": datetime.now().isoformat()})

    def tls_established_client(self, data) -> None:
        if self.verbose:
            print(f"[CLIENT TLS OK] {data.conn.sni}")

    def tls_established_server(self, data) -> None:
        if self.verbose:
            print(f"[UPSTREAM TLS OK] {data.conn.sni}")

    def server_connect_error(self, data) -> None:
        print(f"[CONNECT FAIL] {data.server.address}: {data.server.error}")
        self._write({"type": "server_connect_error", "server": data.server.address,
                     "error": str(data.server.error), "time": datetime.now().isoformat()})

    def websocket_message(self, flow: http.HTTPFlow) -> None:
        msg = flow.websocket.messages[-1]
        arrow = "->" if msg.from_client else "<-"
        preview = msg.text[:200] if msg.is_text else f"<{len(msg.content)} bytes binary>"
        print(f"\033[35m WS\033[0m {arrow} {flow.request.pretty_host}  {preview}")
        self.fh.write(json.dumps({
            "websocket": flow.request.pretty_url, "from_client": msg.from_client,
            "time": datetime.fromtimestamp(msg.timestamp).isoformat(),
            "body": _body(msg.content, "text" if msg.is_text else ""),
        }, ensure_ascii=False) + "\n")
        self.fh.flush()

    def error(self, flow: http.HTTPFlow) -> None:
        self._log(flow)

    def _log(self, flow: http.HTTPFlow) -> None:
        req, resp = flow.request, flow.response
        self.count += 1
        status = resp.status_code if resp else 0
        dur = ""
        if resp and resp.timestamp_end and req.timestamp_start:
            dur = f"{(resp.timestamp_end - req.timestamp_start) * 1000:.0f}ms"

        color = self.COLORS.get(status // 100, "\033[35m")
        size = len(resp.raw_content or b"") if resp else 0
        print(f"{color}{status or 'ERR':>3}\033[0m {req.method:<6} {req.pretty_url}  "
              f"\033[90m{size}B {dur}\033[0m")
        if self.find:
            parts = [("request url", req.pretty_url),
                     ("request body", req.get_text(strict=False) or "")]
            if resp:
                parts.append(("response", resp.get_text(strict=False) or ""))
            for where, text in parts:
                idx = text.find(self.find)
                if idx >= 0:
                    s = max(0, idx - 80)
                    snippet = text[s: idx + len(self.find) + 80].replace("\n", " ")
                    snippet = snippet.replace(self.find, f"\033[1;43;30m{self.find}\033[0m")
                    print(f"  \033[1;33m>>> MATCH '{self.find}' in {where}:\033[0m ...{snippet}...")
        if self.verbose and req.raw_content:
            print(f"      \033[90mbody: {req.get_text(strict=False)[:300]!r}\033[0m")

        record = {
            "id": flow.id,
            "time": datetime.fromtimestamp(req.timestamp_start).isoformat(),
            "request": {
                "method": req.method,
                "url": req.pretty_url,
                "http_version": req.http_version,
                "headers": self._headers(req.headers),
                "body": _body(req.get_content(strict=False), req.headers.get("content-type", "")),
            },
            "response": None,
            "error": str(flow.error) if flow.error else None,
        }
        if resp:
            record["response"] = {
                "status": resp.status_code,
                "reason": resp.reason,
                "headers": self._headers(resp.headers),
                "body": _body(resp.get_content(strict=False), resp.headers.get("content-type", "")),
                "duration_ms": round((resp.timestamp_end - req.timestamp_start) * 1000)
                if resp.timestamp_end else None,
            }
        self.fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.fh.flush()

    def done(self) -> None:
        self.fh.close()
        print(f"\n[+] Captured {self.count} flows -> {self.out_file}")


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
async def run(args: argparse.Namespace) -> None:
    confdir = Path(args.confdir).expanduser()
    opts = Options(
        listen_host=args.host,
        listen_port=args.port,
        confdir=str(confdir),
        ssl_insecure=True,  # don't fail on upstream cert issues
    )
    passthrough = False
    if args.mode == "player":
        # OS-level redirector (WinDivert): grabs only this process's traffic,
        # even though the Roblox player ignores the Windows proxy setting.
        opts.update(mode=[f"local:{args.process}"])
        # Default: log metadata only. Decryption requires the app to trust the CA;
        # app logs must be checked rather than assuming a failed handshake is pinning.
        passthrough = not args.decrypt
        if passthrough:
            # Never decrypt, but still hand us each encrypted chunk (tcp_message)
            # so we can time and size the traffic.
            opts.update(ignore_hosts=[".*"], show_ignored_hosts=True)
        decrypt_all = True  # already limited to the player process
    else:
        decrypt_all = args.all
    if not decrypt_all:
        # Only decrypt Roblox hosts; everything else is tunnelled untouched.
        opts.update(allow_hosts=[ROBLOX_HOST_RE])
    if args.currency_only and not passthrough:
        # Let startup/settings connections pass through with their original TLS.
        # Only the host handled by _override_currency needs interception.
        opts.update(allow_hosts=[r"^economy\.roblox\.com(:\d+)?$"])
        print("[+] Intercepting economy.roblox.com only; other hosts pass through")

    master = DumpMaster(opts, with_termlog=True, with_dumper=False)
    master.options.update(termlog_verbosity="info" if args.verbose else "warn")
    if args.mode == "player" and args.decrypt and args.currency_only:
        # Wait for ClientHello/SNI before deciding where to connect upstream.
        master.options.update(connection_strategy="lazy")
    out = Path(args.out) if args.out else Path("captures") / f"{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    patch = not args.no_cert_install and not passthrough
    capture = RobloxCapture(out, not args.no_redact, confdir, patch, args.verbose, passthrough)
    capture.resolve_currency_host = args.mode == "player" and args.decrypt and args.currency_only
    capture.find = args.find
    if args.find and passthrough:
        print("[!] --find needs decrypted bodies; player mode only sees hostnames. "
              "Use --mode system for website traffic.")
    if args.fake_robux is not None:
        if passthrough:
            print("[!] --fake-robux needs decrypted traffic; it has no effect in player mode. "
                  "Use --mode system and the website.")
        capture.fake_robux = args.fake_robux
    master.addons.add(capture)

    if args.mode == "player":
        print(f"[+] Capturing traffic of process(es): {args.process} "
              f"({'metadata only, TLS passed through' if passthrough else 'DECRYPTING'})")
    else:
        print(f"[+] Proxy listening on {args.host}:{args.port}"
              f" ({'all hosts' if args.all else 'Roblox hosts only'})")
    await master.run()


def main() -> None:
    ap = argparse.ArgumentParser(description="MITM proxy for capturing Roblox app HTTP(S) traffic")
    ap.add_argument("--mode", choices=["player", "system"], default="player",
                    help="player: capture only the Roblox player process (needs admin, default); "
                         "system: classic system-wide HTTP proxy (browsers etc.)")
    ap.add_argument("--process", default="RobloxPlayer" if sys.platform=="darwin" else "RobloxPlayerBeta",
                    help="process name(s) for player mode, comma-separated "
                         "(e.g. RobloxPlayerBeta,Windows10Universal)")
    ap.add_argument("--decrypt", action="store_true",
                    help="player mode: attempt TLS decryption; requires the app to trust the proxy CA")
    ap.add_argument("--fake-robux", type=int, metavar="N",
                    help="rewrite a successfully decrypted currency response locally (cosmetic only)")
    ap.add_argument("--currency-only", action="store_true",
                    help="only attempt TLS interception for economy.roblox.com")
    ap.add_argument("--find", help="highlight requests whose response body contains this text")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8877)
    ap.add_argument("--all", action="store_true", help="decrypt and log all hosts, not only Roblox")
    ap.add_argument("--out", help="output .jsonl file (default captures/<timestamp>.jsonl)")
    ap.add_argument("--confdir", default="~/.mitmproxy", help="mitmproxy CA/config dir")
    ap.add_argument("--no-system-proxy", action="store_true", help="don't change Windows proxy settings")
    ap.add_argument("--no-cert-install", action="store_true", help="don't patch Roblox's cacert.pem")
    ap.add_argument("--no-redact", action="store_true", help="keep cookies/auth headers in the log")
    ap.add_argument("-v", "--verbose", action="store_true", help="print request bodies to console")
    args = ap.parse_args()

    if os.name == "nt":
        os.system("")  # enable ANSI colors in Windows console

    if args.mode == "player":
        if os.name == "nt" and not ctypes.windll.shell32.IsUserAnAdmin():
            sys.exit("[!] Player mode needs an elevated (Administrator) terminal on Windows.")
        sysproxy = None
    else:
        import socket
        with socket.socket() as s:
            try:
                s.bind((args.host, args.port))
            except OSError:
                sys.exit(f"[!] Port {args.port} on {args.host} is already in use "
                         f"(another proxy like Burp/Fiddler?). Use --port <other>.")
        sysproxy = WindowsProxy() if (os.name == "nt" and not args.no_system_proxy) else None
    try:
        if sysproxy:
            sysproxy.enable(args.host, args.port)
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass
    finally:
        if sysproxy:
            sysproxy.restore()


if __name__ == "__main__":
    main()
