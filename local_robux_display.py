"""Persistent, read-only currency response display simulation.

Only the two observed economy routes are supported. No recursive field replacement,
purchase handling, DOM injection, or server-side currency mutation happens here.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from pathlib import Path

from xmodz_paths import diagnostics_root

LOG = logging.getLogger(__name__)
MAX_AMOUNT = 2_000_000_000
USER_ROUTE = re.compile(r'^/+v1/users/([1-9][0-9]*)/currency/?$')
CURRENT_ROUTE = re.compile(r'^/+v1/user/currency/?$')
AUTH_PATHS = {'/v1/users/authenticated', '/v1/users/authenticated/app-launch-info'}


def validate_amount(value):
    if isinstance(value, bool) or not re.fullmatch(r'[0-9]{1,10}', str(value).strip()):
        raise ValueError('Enter a whole Robux display amount between 0 and 2,000,000,000.')
    amount = int(str(value).strip())
    if amount > MAX_AMOUNT:
        raise ValueError('Robux display amount must be between 0 and 2,000,000,000.')
    return amount


def atomic_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name + '.', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class DisplaySettings:
    def __init__(self, path=None):
        self.path = Path(path or diagnostics_root() / 'local-robux-display.json')

    def read(self):
        try:
            value = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(value, dict) or value.get('version') != 1 or type(value.get('enabled')) is not bool:
                raise ValueError('Unsupported display configuration')
            amount = validate_amount(value.get('amount'))
            if type(value.get('amount')) is not int:
                raise ValueError('Stored amount must be an integer')
            source = value.get('source', 'fixed')
            if source not in ('fixed', 'wallet'):
                raise ValueError('Unsupported display source')
            result = {'version': 1, 'enabled': value['enabled'], 'amount': amount}
            if source == 'wallet':
                result['source'] = source
            return result
        except FileNotFoundError:
            return {'version': 1, 'enabled': False, 'amount': 100000}
        except (OSError, ValueError, UnicodeError):
            return {'version': 1, 'enabled': False, 'amount': 100000,
                    'error': 'Display configuration unreadable or invalid; original responses preserved.'}

    def apply(self, enabled, amount, source='fixed'):
        if type(enabled) is not bool:
            raise ValueError('Choose whether Custom Robux Display is enabled.')
        if source not in ('fixed', 'wallet'):
            raise ValueError('Choose a supported local balance source.')
        value = {'version': 1, 'enabled': enabled, 'amount': validate_amount(amount)}
        if source == 'wallet':
            value['source'] = source
        atomic_json(self.path, value)
        return value

    def reset(self):
        config = self.read()
        return self.apply(False, config['amount'], config.get('source', 'fixed'))

    def wallet_amount(self, user_id):
        """Only expose the persisted wallet belonging to the observed account."""
        try:
            value = json.loads((self.path.parent / 'local-inventory.json').read_bytes())
            if (type(user_id) is not int or user_id <= 0 or not isinstance(value, dict)
                    or type(value.get('activeUserId')) is not int or value['activeUserId'] != user_id
                    or type(value.get('previewBalance')) is not int):
                raise ValueError('Wallet account or amount unavailable')
            return validate_amount(value['previewBalance']), None
        except (OSError, ValueError, UnicodeError):
            return None, 'local wallet unavailable or account not identified; original balance preserved'


def balance_route(host, target, method='GET'):
    # Keep repeated leading slashes: they exist in captured Player requests.
    path = target.split('?', 1)[0]
    return host == 'economy.roblox.com' and method == 'GET' and bool(
        USER_ROUTE.fullmatch(path) or CURRENT_ROUTE.fullmatch(path))


def identity_route(host, target, method='GET'):
    return host == 'users.roblox.com' and method == 'GET' and target.split('?', 1)[0] in AUTH_PATHS


def interested(host, target, method='GET'):
    return balance_route(host, target, method) or identity_route(host, target, method)


class BalanceDisplay:
    def __init__(self, settings=None, evidence_dir=None, on_identity=None):
        self.settings = settings or DisplaySettings()
        self.evidence_dir = Path(evidence_dir or diagnostics_root() / 'robux-display')
        self.user_id = None  # Never infer the active account from a balance lookup.
        self.on_identity = on_identity

    def process(self, host, target, method, status, headers, body, editable=True):
        """Return original bytes unless a supported successful balance read changes."""
        if not interested(host, target, method):
            return body
        from mitmproxy.net import encoding
        fields = {str(k).lower(): str(v) for k, v in headers}
        try:
            plain = encoding.decode(body, fields.get('content-encoding', 'identity'))
            parsed = json.loads(plain)
        except (ValueError, UnicodeError, OSError):
            parsed = None
        if identity_route(host, target, method):
            uid = parsed.get('id') if str(status) == '200' and isinstance(parsed, dict) else None
            self.user_id = uid if type(uid) is int and uid > 0 else None
            if self.user_id is not None:
                try:
                    atomic_json(self.evidence_dir / 'account.json', {'userId': self.user_id,
                        'source': 'users.roblox.com authenticated response', 'relayPid': os.getpid()})
                except OSError:
                    LOG.warning('[ROBUX DISPLAY] Could not save observed account identity')
            if self.on_identity is not None:
                self.on_identity(self.user_id)
            return body
        config = self.settings.read()  # Reload across processes, including existing TLS connections.
        reason = config.get('error') or 'disabled'
        changed = False
        original = parsed.get('robux') if isinstance(parsed, dict) else None
        match = USER_ROUTE.fullmatch(target.split('?', 1)[0])
        if not editable:
            reason = 'observation-only relay'
        elif str(status) != '200':
            reason = 'upstream status is not 200'
        elif type(original) is not int or original < 0:
            reason = 'missing or unexpected robux balance field'
        elif match and (self.user_id is None or int(match[1]) != self.user_id):
            reason = 'balance user is not the authenticated account; refresh after account identification'
        elif config['enabled']:
            amount, wallet_error = (self.settings.wallet_amount(self.user_id) if config.get('source') == 'wallet'
                                    else (config['amount'], None))
            if wallet_error:
                reason = wallet_error
            else:
                config['amount'] = amount
                result = dict(parsed)
                result['robux'] = amount
                try:
                    replacement = encoding.encode(json.dumps(result, separators=(',', ':')).encode(),
                                                  fields.get('content-encoding', 'identity'))
                    changed = replacement != body
                    reason = 'local wallet balance applied' if config.get('source') == 'wallet' else 'local balance response applied'
                except (ValueError, UnicodeError, OSError):
                    reason = 'response encoding unsupported; original preserved'
                    replacement = body
        route = 'user' if match else 'current-user'
        try:
            self.evidence_dir.mkdir(parents=True, exist_ok=True)
            (self.evidence_dir / f'{route}-original.bin').write_bytes(body)
            atomic_json(self.evidence_dir / f'{route}-original.json', {
                'host': host, 'path': target.split('?', 1)[0], 'status': str(status),
                'contentEncoding': fields.get('content-encoding', 'identity'), 'response': parsed})
            atomic_json(self.evidence_dir / 'status.json', {
                'enabled': config['enabled'], 'amount': config['amount'], 'route': route,
                'originalBalance': original, 'responseRewritten': changed, 'reason': reason,
                'source': config.get('source', 'fixed'),
                'clientRenderingVerified': False})
        except OSError:
            LOG.warning('[ROBUX DISPLAY] Could not save local comparison evidence')
        LOG.info('[ROBUX DISPLAY] %s: %s', route, reason)
        return replacement if changed else body


def process_response(session, target, method, status, headers, body):
    display = getattr(session, 'balance_display', None)
    if display is None:
        return body
    return display.process(session.host, target, method, status, headers, body,
                           editable=session.edit)
