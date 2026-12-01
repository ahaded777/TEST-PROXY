import gzip
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from hpack import Encoder,Decoder
import local_cosmetic_preview as preview
from session_currency_proxy import HTTP2,frame
from test_session_purchase_mock import frames


class CosmeticPageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'diagnostics').mkdir()
        (self.root/'diagnostics/local-cosmetic-previews.json').write_text('{"plusPage":true}')
        self.patch=patch.object(preview,'ROOT',self.root);self.patch.start();self.addCleanup(self.patch.stop)
        self.session=SimpleNamespace(host='www.roblox.com',page_preview=True,inventory=None,
            simulate_purchases=False,capture_purchases=False,edit=True,output=self.root,balance=1,modified=0)
        self.http=HTTP2(self.session)
        self.html=b'<html><body><h1>Roblox Plus</h1><button id="subscribe">Subscribe</button></body></html>'

    def test_html_banner_is_labeled_and_existing_purchase_button_is_untouched(self):
        result=preview.rewrite('www.roblox.com','/plus',200,[('content-type','text/html')],self.html)
        self.assertIn(preview.MARKER,result)
        self.assertIn(b'LOCAL COSMETIC PREVIEW',result)
        self.assertIn(b'<button id="subscribe">Subscribe</button>',result)
        self.assertNotIn(b'<script',result)
        self.assertEqual(preview.rewrite('www.roblox.com','/plus',200,[('content-type','text/html')],result),result)

    def test_other_hosts_json_status_and_checkout_are_not_modified(self):
        for host,path,kind in [('apis.roblox.com','/subscriptions/v1/status','application/json'),
                               ('www.roblox.com','/checkout','text/html'),
                               ('www.roblox.com','/plus','application/json')]:
            self.assertIs(preview.rewrite(host,path,200,[('content-type',kind)],self.html),self.html)
        self.assertIs(preview.rewrite('www.roblox.com','/plus',200,[('content-type','text/html')],self.html,'POST'),self.html)

    def test_http1_gzip_page_is_reencoded_with_correct_length_and_csp(self):
        request=b'GET /plus HTTP/1.1\r\nHost: www.roblox.com\r\n\r\n'
        self.assertEqual(self.http.feed(request,True),request)
        body=gzip.compress(self.html)
        response=b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Encoding: gzip\r\nContent-Security-Policy: default-src self\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body
        result=self.http.feed(response,False)
        headers,compressed=result.split(b'\r\n\r\n',1)
        self.assertIn(preview.MARKER,gzip.decompress(compressed))
        self.assertIn(b'content-security-policy: default-src self',headers.lower())
        self.assertIn(b'content-length: '+str(len(compressed)).encode(),headers.lower())

    def test_http2_html_is_labeled_without_modifying_client_request(self):
        encoder=Encoder()
        request=HTTP2.PREFACE+frame(1,5,1,encoder.encode([
            (':method','GET'),(':scheme','https'),(':authority','www.roblox.com'),(':path','/plus')]))
        self.assertEqual(self.http.feed(request,True),request)
        server=Encoder();response=frame(1,4,1,server.encode([
            (':status','200'),('content-type','text/html'),('content-length',str(len(self.html)))]))
        response+=frame(0,1,1,self.html)
        result=frames(self.http.feed(response,False));headers=dict(Decoder().decode(result[0][3]))
        body=b''.join(row[3] for row in result if row[0]==0)
        self.assertIn(preview.MARKER,body)
        self.assertEqual(int(headers['content-length']),len(body))

    def test_existing_checkout_post_is_forwarded_unchanged(self):
        body=b'{"synthetic":true}'
        request=b'POST /checkout HTTP/1.1\r\nHost: www.roblox.com\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body
        result=self.http.feed(request,True)
        self.assertTrue(result.startswith(b'POST /checkout HTTP/1.1'))
        self.assertTrue(result.endswith(body))
        self.assertNotIn(b'__local_purchase_simulation_probe__',result)


if __name__=='__main__':unittest.main()
