"""Pure account-security and push rules (no Flask or database imports).

* TOTP (RFC 6238, SHA-1, 6 digits, 30 s) implemented with the standard library so it can be
  verified against the RFC test vectors.
* One-time backup codes (stored only as keyed hashes).
* Secret encryption at rest (Fernet; the `cryptography` package is imported lazily).
* Web-push helpers: subscription validation, payload building, what to push.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import struct
import time
from urllib.parse import quote, urlparse

TOTP_PERIOD = 30
TOTP_DIGITS = 6
BACKUP_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'   # no 0/O/1/I
BACKUP_COUNT = 8


# ----------------------------------------------------------------------- TOTP
def new_secret():
    return base64.b32encode(os.urandom(20)).decode('ascii').rstrip('=')


def _key(secret):
    s = re.sub(r'[\s-]', '', str(secret or '')).upper()
    return base64.b32decode(s + '=' * (-len(s) % 8))


def hotp(secret, counter, digits=TOTP_DIGITS):
    digest = hmac.new(_key(secret), struct.pack('>Q', int(counter)), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** digits)).zfill(digits)


def totp_at(secret, when=None, period=TOTP_PERIOD, digits=TOTP_DIGITS):
    return hotp(secret, int((time.time() if when is None else when) // period), digits)


def normalise_code(code):
    c = re.sub(r'[\s-]', '', str(code or ''))
    return c if re.fullmatch(r'\d{6}', c) else None


def verify_totp(secret, code, when=None, last_step=0, window=1, period=TOTP_PERIOD):
    """Return the matched time-step (int) or None.

    A code is accepted for the current step +/- `window` steps, and only if its step is
    greater than `last_step`, so a code can never be used twice.
    """
    code = normalise_code(code)
    if not code:
        return None
    step_now = int((time.time() if when is None else when) // period)
    match = None
    for step in range(step_now - window, step_now + window + 1):
        if step > int(last_step or 0) and hmac.compare_digest(hotp(secret, step), code):
            match = step                     # keep scanning: constant work, prefer the latest
    return match


def otpauth_uri(secret, account, issuer='AssetTrack 360'):
    return (f'otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}'
            f'&issuer={quote(issuer)}&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_PERIOD}')


def format_secret(secret):
    return ' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))


# ---------------------------------------------------------------- backup codes
def _backup_hash(code, pepper):
    clean = re.sub(r'[\s-]', '', str(code or '')).upper()
    return hmac.new(str(pepper).encode(), clean.encode(), hashlib.sha256).hexdigest()


def new_backup_codes(pepper, count=BACKUP_COUNT):
    """Returns (plain_codes, hashes). Plain codes are shown to the user once and never stored."""
    plain = []
    while len(plain) < count:
        raw = ''.join(BACKUP_ALPHABET[b % len(BACKUP_ALPHABET)] for b in os.urandom(10))
        code = f'{raw[:5]}-{raw[5:]}'
        if code not in plain:
            plain.append(code)
    return plain, [_backup_hash(c, pepper) for c in plain]


def use_backup_code(code, hashes, pepper):
    """Returns (ok, remaining_hashes). A matched hash is removed (single use)."""
    clean = re.sub(r'[\s-]', '', str(code or '')).upper()
    if not re.fullmatch(r'[A-Z0-9]{10}', clean):
        return False, list(hashes or [])
    candidate = _backup_hash(clean, pepper)
    remaining, ok = [], False
    for h in hashes or []:
        if not ok and hmac.compare_digest(h, candidate):
            ok = True
            continue
        remaining.append(h)
    return ok, remaining


# ----------------------------------------------------------- secret encryption
def _fernet(key_material):
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(('at360-2fa:' + str(key_material)).encode()).digest()))


def encrypt_secret(secret, key_material):
    return _fernet(key_material).encrypt(secret.encode()).decode()


def decrypt_secret(token, key_material):
    """Returns the secret, or None if the key is wrong or the token is damaged."""
    try:
        return _fernet(key_material).decrypt(token.encode()).decode()
    except Exception:
        return None


# -------------------------------------------------------------------- web push
PUSH_ENDPOINT_MAX = 600


def valid_push_subscription(data):
    """Validate a browser PushSubscription.toJSON() object. Returns (clean_dict | None, reason)."""
    if not isinstance(data, dict):
        return None, 'not_an_object'
    endpoint = str(data.get('endpoint') or '')
    keys = data.get('keys') if isinstance(data.get('keys'), dict) else {}
    p256dh, auth = str(keys.get('p256dh') or ''), str(keys.get('auth') or '')
    parsed = urlparse(endpoint)
    if parsed.scheme != 'https' or not parsed.netloc or len(endpoint) > PUSH_ENDPOINT_MAX:
        return None, 'bad_endpoint'
    if not re.fullmatch(r'[A-Za-z0-9_-]{80,100}', p256dh):     # 65-byte point, base64url
        return None, 'bad_p256dh'
    if not re.fullmatch(r'[A-Za-z0-9_-]{20,30}', auth):        # 16-byte secret, base64url
        return None, 'bad_auth'
    return {'endpoint': endpoint, 'p256dh': p256dh, 'auth': auth}, 'ok'


def build_push_payload(title, body, url='/', severity='INFO', tag=None):
    """Small JSON payload (push services cap it at about 4 KB). Only a relative URL is allowed."""
    if not str(url).startswith('/') or str(url).startswith('//'):
        url = '/'
    return json.dumps({'title': str(title)[:80], 'body': str(body)[:160], 'url': url,
                       'severity': str(severity).upper(), 'tag': (str(tag)[:60] if tag else None)},
                      separators=(',', ':'))


def push_status_action(status_code):
    """What to do with a subscription after the push service answered."""
    if status_code is None:
        return 'retry'          # network error
    if status_code in (404, 410):
        return 'delete'         # subscription expired or unsubscribed
    if 200 <= status_code < 300:
        return 'ok'
    if status_code in (400, 401, 403):
        return 'disable'        # our keys/payload are wrong; do not keep hammering
    return 'retry'


def should_push(severity, kind):
    """Push only things worth interrupting someone for."""
    return str(severity).upper() in ('CRITICAL', 'HIGH', 'WARNING') or kind == 'SOS'


def generate_vapid_keys():
    """Returns (private_b64url_raw32, public_b64url_uncompressed65) for env VAPID_PRIVATE_KEY / VAPID_PUBLIC_KEY."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    raw_private = key.private_numbers().private_value.to_bytes(32, 'big')
    raw_public = key.public_key().public_bytes(serialization.Encoding.X962,
                                                serialization.PublicFormat.UncompressedPoint)
    b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip('=')
    return b64(raw_private), b64(raw_public)
