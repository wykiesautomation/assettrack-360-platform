"""Sends a real web push (pywebpush: encryption + VAPID signature) to a local HTTP server that plays the
push service, then decrypts it the way a browser would. Proves the payload and VAPID header are valid.
It does NOT prove delivery by Google/Mozilla/Apple or display on a phone."""
import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

pytest.importorskip('pywebpush'); pytest.importorskip('http_ece'); pytest.importorskip('flask')
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature  # noqa: E402

b64d = lambda s: base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))
b64e = lambda b: base64.urlsafe_b64encode(b).decode().rstrip('=')


class FakePushService(BaseHTTPRequestHandler):
    captured = {}
    status = 201

    def do_POST(self):
        FakePushService.captured = {'headers': {k.lower(): v for k, v in self.headers.items()}, 'body': self.rfile.read(int(self.headers['Content-Length']))}
        self.send_response(FakePushService.status); self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture()
def push_server():
    server = HTTPServer(('127.0.0.1', 0), FakePushService)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    FakePushService.status = 201
    yield f'http://127.0.0.1:{server.server_port}/push/abc'
    server.shutdown()


def test_real_pywebpush_message_decrypts_and_vapid_signature_verifies(app, push_server, monkeypatch):
    from app import push_service, security_rules as sr
    vapid_priv, vapid_pub = sr.generate_vapid_keys()
    monkeypatch.setenv('VAPID_PRIVATE_KEY', vapid_priv); monkeypatch.setenv('VAPID_PUBLIC_KEY', vapid_pub)
    monkeypatch.setenv('VAPID_SUBJECT', 'mailto:ops@example.com')
    # the "browser": its own key pair and auth secret
    browser_key = ec.generate_private_key(ec.SECP256R1()); auth = b'0123456789abcdef'
    p256dh = b64e(browser_key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    sub = SimpleNamespace(endpoint=push_server, p256dh=p256dh, auth=b64e(auth))
    payload = sr.build_push_payload('CRITICAL: Truck 1', 'Crash detected.', '/asset/1', 'CRITICAL', 'safety-1')

    with app.app_context():
        assert push_service.send_one(sub, payload, urgent=True) == 201

    got = FakePushService.captured
    assert got['headers'].get('content-encoding') == 'aes128gcm' and got['headers'].get('urgency') == 'high'
    import http_ece
    plain = http_ece.decrypt(got['body'], private_key=browser_key, auth_secret=auth, version='aes128gcm')
    assert json.loads(plain) == json.loads(payload)

    # VAPID: "Authorization: vapid t=<jwt>,k=<public key>"
    auth_header = got['headers']['authorization']
    assert auth_header.lower().startswith('vapid ')
    parts = dict(p.strip().split('=', 1) for p in auth_header[6:].split(','))
    assert parts['k'] == vapid_pub
    head, claims, sig = parts['t'].split('.')
    raw = b64d(sig); assert len(raw) == 64
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64d(vapid_pub))
    pub.verify(encode_dss_signature(int.from_bytes(raw[:32], 'big'), int.from_bytes(raw[32:], 'big')),
               f'{head}.{claims}'.encode(), ec.ECDSA(hashes.SHA256()))             # raises if the signature is wrong
    claims = json.loads(b64d(claims))
    assert claims['sub'] == 'mailto:ops@example.com' and claims['aud'] == push_server.rsplit('/push', 1)[0] and claims['exp'] > time.time()


def test_push_service_status_codes_reach_the_cleanup_logic(app, push_server, monkeypatch):
    from app import db, push_service, security_rules as sr
    from app.security_models import PushSubscription
    from conftest import make_user
    vapid_priv, vapid_pub = sr.generate_vapid_keys()
    monkeypatch.setenv('VAPID_PRIVATE_KEY', vapid_priv); monkeypatch.setenv('VAPID_PUBLIC_KEY', vapid_pub)
    cid, uid = make_user(app)
    key = ec.generate_private_key(ec.SECP256R1())
    p256dh = b64e(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    with app.app_context():
        db.session.add(PushSubscription(user_id=uid, customer_id=cid, endpoint=push_server, p256dh=p256dh, auth=b64e(b'0123456789abcdef')))
        db.session.commit()
        FakePushService.status = 201
        assert push_service.push_to_customer(cid, sr.build_push_payload('t', 'b')) == 1
        FakePushService.status = 410                      # the push service says the subscription is gone
        assert push_service.push_to_customer(cid, sr.build_push_payload('t', 'b')) == 0
        assert PushSubscription.query.count() == 0
