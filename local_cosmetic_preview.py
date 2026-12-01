"""Narrow local HTML previews for Roblox Plus and the Robux Send test page."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent
HOSTS={'www.roblox.com','roblox.com'}
PLUS_PATHS={'/plus','/subscriptions/PlusSubscription'}
ROBUX_PATHS={'/upgrades/robux','/buy-robux'}
MARKER=b'data-local-plus-cosmetic-preview'
ROBUX_MARKER=b'data-local-robux-send-simulator'


def settings():
    try:return json.loads((ROOT/'diagnostics/local-cosmetic-previews.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}


def enabled():
    value=settings()
    return value.get('plusPage') is True or value.get('robuxBalancePreview') is True


def matches(host,target,method='GET'):
    path=urlsplit(target).path.rstrip('/')
    if not enabled() or host not in HOSTS or method!='GET':return False
    value=settings()
    return ((path in PLUS_PATHS and value.get('plusPage') is True)
            or (path in ROBUX_PATHS and value.get('robuxPageHtmlReplacement') is True))


def rewrite_headers(host,target,headers,method='GET'):
    """Replace response policy only when serving the self-contained local test page."""
    if not matches(host,target,method) or urlsplit(target).path.rstrip('/') not in ROBUX_PATHS:
        return headers
    def name(header):
        return header.decode('latin1').lower() if isinstance(header,bytes) else str(header).lower()
    result=[(key,value) for key,value in headers
            if name(key) not in ('content-security-policy','content-security-policy-report-only','content-type')]
    csp=("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
         "img-src data:; font-src data:; connect-src 'none'; form-action 'none'; "
         "frame-src 'none'; object-src 'none'; base-uri 'none'")
    if headers and isinstance(headers[0][0],bytes):
        result.extend([(b'content-type',b'text/html; charset=utf-8'),
                       (b'content-security-policy',csp.encode('latin1'))])
    else:
        result.extend([('content-type','text/html; charset=utf-8'),
                       ('content-security-policy',csp)])
    return result


PLUS_BANNER='''<aside data-local-plus-cosmetic-preview="true" role="note"
style="position:sticky;top:0;z-index:2147483647;padding:16px 24px;background:#18243a;color:#edf4ff;border-bottom:2px solid #779fff;font:14px/1.5 Arial,sans-serif;text-align:center">
<strong>LOCAL COSMETIC PREVIEW &#183; Roblox Plus</strong><br>
Your local profile badge preview is enabled. This page still shows your real subscription status and purchase options.
</aside>'''.encode('utf-8')


def _robux_test_page(balance):
    template=ROOT/'robux_send_preview_template.html'
    try:html=template.read_text(encoding='utf-8')
    except OSError:return None
    return (html.replace('__BALANCE_FORMATTED__',f'{balance:,}')
                .replace('__BALANCE__',str(balance)).encode('utf-8'))


def rewrite(host,target,status,headers,body,method='GET'):
    if not matches(host,target,method) or str(status)!='200':return body
    path=urlsplit(target).path.rstrip('/')
    if path in ROBUX_PATHS:
        value=settings();balance=value.get('robuxBalance')
        if isinstance(balance,bool) or not isinstance(balance,int) or balance<0:return body
        page=_robux_test_page(balance)
        if page is None:return body
        try:
            (ROOT/'diagnostics/robux-balance-preview-status.json').write_text(json.dumps({
                'screen':'robux-purchase-webview','balance':balance,'local_simulator_served':True,
                'real_purchase_controls_present':False,'send_network_requests':False},indent=2),encoding='utf-8')
        except OSError:pass
        print('[LOCAL PAGE PREVIEW] Served local Robux Send simulator; no purchase or transfer controls',flush=True)
        return page
    content_type=next((str(v).lower() for k,v in headers if str(k).lower()=='content-type'),'')
    if 'text/html' not in content_type or MARKER in body:return body
    opening=re.search(rb'<body\b[^>]*>',body,re.I)
    if not opening:return body
    result=body[:opening.end()]+PLUS_BANNER+body[opening.end():]
    try:
        (ROOT/'diagnostics/cosmetic-preview-status.json').write_text(json.dumps({
            'screen':'plus','phase':'html_banner_applied','host':host,'path':path,
            'subscription_data_modified':False,'purchase_controls_modified':False},indent=2),encoding='utf-8')
    except OSError:pass
    print('[LOCAL PAGE PREVIEW] Added labeled cosmetic banner to Plus page HTML',flush=True)
    return result
