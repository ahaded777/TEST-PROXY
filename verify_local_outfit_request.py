"""Exercise a saved test look through the running simulation proxy, without cookies."""
import argparse
import http.client
import json
from pathlib import Path
import ssl

import certifi

from owned_outfit_sync import ROOT, selection


def apply_saved_test_look(name):
    if name not in ('original', 'alternative', 'baseline'):
        raise ValueError('Only explicitly saved own-account test looks are available')
    root = ROOT/'diagnostics/owned-game-sync'
    saved = json.loads((root/'live-test-selection-backup.json').read_text())
    state = json.loads((ROOT/'diagnostics/local-inventory.json').read_text())
    if state.get('activeUserId') != saved['owner']:
        raise ValueError('Active account changed; no test request submitted')
    context = ssl.create_default_context(cafile=certifi.where())
    context.set_alpn_protocols(['http/1.1'])
    context.keylog_filename = str(ROOT/'diagnostics/roblox-tls.keys')
    connection = http.client.HTTPSConnection('127.0.0.1', 8877, context=context, timeout=35)
    connection.set_tunnel('avatar.roblox.com', 443)
    try:
        # No Cookie, Authorization, or client certificate is sent. The local
        # simulator handles this route; a direct upstream request has no user
        # credentials with which to save an account avatar.
        body = json.dumps({'avatarModel':saved[name]}, allow_nan=False).encode()
        connection.request('POST', '/v1/avatar/set-wearing-assets', body=body,
                           headers={'Content-Type':'application/json'})
        response = connection.getresponse()
        value = json.loads(response.read())
        if response.status != 200 or value.get('success') is not True:
            raise RuntimeError('The local outfit simulator did not confirm the request')
    finally:
        connection.close()
    _, config = selection()
    if config['selectedAssetCount'] != len(saved[name]['assets']):
        raise RuntimeError('Saved local selection does not match the requested test look')
    result = {'local_request_confirmed':True, 'test_look':name,
              'selected_asset_count':config['selectedAssetCount'], 'fingerprint':config['fingerprint'],
              'account_credentials_sent':False, 'account_avatar_saved':False,
              'live_appearance_verified':False}
    (root/f'live-request-{name}.json').write_text(json.dumps(result, indent=2)+'\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('look', choices=['original', 'alternative', 'baseline'])
    args = parser.parse_args()
    print(json.dumps(apply_saved_test_look(args.look)))
