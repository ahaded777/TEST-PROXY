"""Verify upstream routing through a temporary proxy, without changing OS settings."""
import asyncio
from http.client import HTTPResponse
import json
import socket
import ssl
import tempfile
from pathlib import Path

from mitmproxy import http
from mitmproxy.options import Options
from mitmproxy.test import tflow
from mitmproxy.tools.dump import DumpMaster

from roblox_proxy import RobloxCapture


async def main():
    with tempfile.TemporaryDirectory(prefix="currency-proxy-check-") as temp:
        ready = asyncio.Event()

        class Probe(RobloxCapture):
            def running(self):
                ready.set()

        opts = Options(listen_host="127.0.0.1", listen_port=18877)
        master = DumpMaster(opts, with_termlog=False, with_dumper=False)
        master.options.update(connection_strategy="lazy")
        addon = Probe(Path(temp) / "test.jsonl", True, Path.home() / ".mitmproxy", False, False)
        addon.resolve_currency_host = True
        addon.fake_robux = 67676767
        master.addons.add(addon)
        task = asyncio.create_task(master.run())
        try:
            await asyncio.wait_for(ready.wait(), 10)

            def request():
                context = ssl.create_default_context(cafile=str(Path.home() / ".mitmproxy" / "mitmproxy-ca-cert.pem"))
                with socket.create_connection(("127.0.0.1", 18877), timeout=10) as conn:
                    # Reproduce the unreachable destination observed in local capture.
                    conn.sendall(b"CONNECT 128.116.121.5:443 HTTP/1.1\r\nHost: 128.116.121.5:443\r\n\r\n")
                    headers = b""
                    while not headers.endswith(b"\r\n\r\n"):
                        chunk = conn.recv(1)
                        if not chunk:
                            raise RuntimeError("Proxy closed CONNECT")
                        headers += chunk
                    assert b" 200 " in headers.split(b"\r\n")[0], headers
                    with context.wrap_socket(conn, server_hostname="economy.roblox.com") as tls:
                        tls.sendall(b"GET /v1/users/1/currency HTTP/1.1\r\nHost: economy.roblox.com\r\nConnection: close\r\n\r\n")
                        response = HTTPResponse(tls)
                        response.begin()
                        response.read()
                        return response.status

            status = await asyncio.wait_for(asyncio.to_thread(request), 20)
            assert status == 401, status
            print("PASS: unreachable captured IP rerouted; verified TLS; real HTTP 401 received")

            flow = tflow.tflow(resp=True)
            flow.request = http.Request.make("GET", "https://economy.roblox.com//v1/users/1/currency")
            flow.response = http.Response.make(200, b'{"robux":234}', {"content-type": "application/json"})
            addon.response(flow)
            assert json.loads(flow.response.text)["robux"] == 67676767
            print("PASS: successful currency response rewritten from 234 to 67676767")
        finally:
            master.shutdown()
            await task


if __name__ == "__main__":
    asyncio.run(main())
