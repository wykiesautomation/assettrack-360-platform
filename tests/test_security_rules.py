"""Pure tests for app/security_rules.py (RFC 6238 vectors, backup codes, push helpers)."""
import base64
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('security_rules', Path(__file__).resolve().parents[1] / 'app' / 'security_rules.py')
sr = importlib.util.module_from_spec(spec); spec.loader.exec_module(sr)

RFC_SECRET = base64.b32encode(b'12345678901234567890').decode().rstrip('=')


@pytest.mark.parametrize('when,expected', [(59, '287082'), (1111111109, '081804'), (1111111111, '050471'),
                                            (1234567890, '005924'), (2000000000, '279037'), (20000000000, '353130')])
def test_totp_matches_rfc6238_vectors(when, expected):
    assert sr.totp_at(RFC_SECRET, when) == expected


def test_totp_matches_pyotp_if_installed():
    pyotp = pytest.importorskip('pyotp')
    s = sr.new_secret()
    for t in (0, 1700000000, 1790000000):
        assert sr.totp_at(s, t) == pyotp.TOTP(s).at(t)


def test_verify_accepts_current_and_neighbour_steps_only():
    t = 1700000000
    for off, ok in ((0, True), (-30, True), (30, True), (-60, False), (60, False)):
        assert (sr.verify_totp(RFC_SECRET, sr.totp_at(RFC_SECRET, t + off), when=t) is not None) is ok


def test_verify_blocks_replay_and_bad_input():
    t = 1700000000
    code = sr.totp_at(RFC_SECRET, t)
    step = sr.verify_totp(RFC_SECRET, code, when=t)
    assert step == t // 30
    assert sr.verify_totp(RFC_SECRET, code, when=t, last_step=step) is None      # replay
    assert sr.verify_totp(RFC_SECRET, '12345', when=t) is None
    assert sr.verify_totp(RFC_SECRET, 'abcdef', when=t) is None
    assert sr.verify_totp(RFC_SECRET, None, when=t) is None
    assert sr.verify_totp(RFC_SECRET, ' ' + code[:3] + ' ' + code[3:], when=t) == step   # spaces ok


def test_secret_shape_and_uri():
    s = sr.new_secret()
    assert len(s) == 32 and s.isalnum() and s == s.upper()
    uri = sr.otpauth_uri(s, 'a b@x.com')
    assert uri.startswith('otpauth://totp/AssetTrack%20360:a%20b%40x.com?secret=' + s)


def test_backup_codes_single_use_and_hashed():
    plain, hashes = sr.new_backup_codes('pepper')
    assert len(plain) == 8 and len(set(plain)) == 8 and all(len(h) == 64 for h in hashes)
    assert plain[0] not in json.dumps(hashes)
    ok, rest = sr.use_backup_code(plain[0].lower(), hashes, 'pepper')   # case-insensitive
    assert ok and len(rest) == 7
    ok2, rest2 = sr.use_backup_code(plain[0], rest, 'pepper')           # already used
    assert not ok2 and len(rest2) == 7
    assert not sr.use_backup_code(plain[1], hashes, 'other-pepper')[0]
    assert not sr.use_backup_code('short', hashes, 'pepper')[0]


def test_secret_encryption_roundtrip_and_wrong_key():
    token = sr.encrypt_secret('ABC234', 'key1')
    assert 'ABC234' not in token and sr.decrypt_secret(token, 'key1') == 'ABC234'
    assert sr.decrypt_secret(token, 'key2') is None and sr.decrypt_secret('garbage', 'key1') is None


GOOD = {'endpoint': 'https://fcm.googleapis.com/fcm/send/abc', 'keys': {'p256dh': 'B' + 'x' * 86, 'auth': 'a' * 22}}

def test_push_subscription_validation():
    assert sr.valid_push_subscription(GOOD)[0]['endpoint'].startswith('https://')
    bad = dict(GOOD, endpoint='http://evil.example/x'); assert sr.valid_push_subscription(bad)[1] == 'bad_endpoint'
    assert sr.valid_push_subscription(dict(GOOD, endpoint='https://x/' + 'a' * 700))[1] == 'bad_endpoint'
    assert sr.valid_push_subscription(dict(GOOD, keys={'p256dh': 'short', 'auth': 'a' * 22}))[1] == 'bad_p256dh'
    assert sr.valid_push_subscription(dict(GOOD, keys={'p256dh': GOOD['keys']['p256dh'], 'auth': '!'}))[1] == 'bad_auth'
    assert sr.valid_push_subscription('x')[1] == 'not_an_object'


def test_payload_limits_and_relative_url_only():
    p = json.loads(sr.build_push_payload('T' * 200, 'B' * 500, '/alarms', 'critical', 'a1'))
    assert len(p['title']) == 80 and len(p['body']) == 160 and p['url'] == '/alarms' and p['severity'] == 'CRITICAL'
    assert json.loads(sr.build_push_payload('t', 'b', 'https://evil.example'))['url'] == '/'
    assert json.loads(sr.build_push_payload('t', 'b', '//evil.example'))['url'] == '/'


def test_status_actions_and_should_push():
    assert [sr.push_status_action(c) for c in (201, 404, 410, 401, 429, 500, None)] == ['ok', 'delete', 'delete', 'disable', 'retry', 'retry', 'retry']
    assert sr.should_push('CRITICAL', 'ALARM') and sr.should_push('WARNING', 'ALARM') and not sr.should_push('INFO', 'ALARM')


def test_vapid_keys_shape_and_compatible_with_py_vapid():
    priv, pub = sr.generate_vapid_keys()
    assert len(base64.urlsafe_b64decode(priv + '==')) == 32
    raw = base64.urlsafe_b64decode(pub + '==')
    assert len(raw) == 65 and raw[0] == 4
    vapid = pytest.importorskip('py_vapid')
    v = vapid.Vapid.from_string(priv)
    from cryptography.hazmat.primitives import serialization
    got = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    assert got == raw
