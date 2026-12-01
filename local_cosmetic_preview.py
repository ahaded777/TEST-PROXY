"""Clearly labeled HTML-only preview on the Plus information page."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent
HOSTS={'www.roblox.com','roblox.com'}
PATHS={'/plus','/subscriptions/PlusSubscription'}


def enabled():
    try:
        settings=json.loads((ROOT/'diagnostics/local-cosmetic-previews.json').read_text())
        return settings.get('plusPage') is True
    except (OSError,ValueError):return False


def matches(host,target,method='GET'):
    return enabled() and host in HOSTS and method=='GET' and urlsplit(target).path.rstrip('/') in PATHS


MARKER=b'data-local-plus-cosmetic-preview'
BANNER='''<aside data-local-plus-cosmetic-preview="true" role="note"
style="position:sticky;top:0;z-index:2147483647;padding:16px 24px;background:#18243a;color:#edf4ff;border-bottom:2px solid #779fff;font:14px/1.5 Arial,sans-serif;text-align:center">
<strong>LOCAL COSMETIC PREVIEW &#183; Roblox Plus</strong><br>
Your local profile badge preview is enabled. This page still shows your real subscription status and purchase options.
</aside>'''.encode('utf-8')


def rewrite(host,target,status,headers,body,method='GET'):
    if not matches(host,target,method) or str(status)!='200':return body
    content_type=next((str(v).lower() for k,v in headers if str(k).lower()=='content-type'),'')
    if 'text/html' not in content_type or MARKER in body:return body
    opening=re.search(rb'<body\b[^>]*>',body,re.I)
    if not opening:return body
    result=body[:opening.end()]+BANNER+body[opening.end():]
    try:
        (ROOT/'diagnostics/cosmetic-preview-status.json').write_text(json.dumps({
            'screen':'plus','phase':'html_banner_applied','host':host,'path':urlsplit(target).path,
            'subscription_data_modified':False,'purchase_controls_modified':False},indent=2))
    except OSError:pass
    print('[LOCAL PAGE PREVIEW] Added labeled cosmetic banner to Plus page HTML',flush=True)
    return result
