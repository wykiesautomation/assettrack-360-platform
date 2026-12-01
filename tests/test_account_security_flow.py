"""End-to-end tests of two-factor sign-in and web push against the real app (SQLite)."""
import json
import re
import time

import pytest

pytest.importorskip('flask')
from conftest import make_user  # noqa: E402

PW = 'CorrectHorse!42'


def csrf_from(client, path='/security'):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def login(client, email='boss@example.com', password=PW):
    return client.post('/login', data={'email': email, 'password': password})


def secret_for(app, email='boss@example.com'):
    from app import db
    from app.models import User
    from app.security_models import UserTwoFactor
    from app import security_rules as sr
    with app.app_context():
        user = User.query.filter_by(email=email).first()
        row = UserTwoFactor.query.filter_by(user_id=user.id).first()
        return sr.decrypt_secret(row.secret_enc, app.config['SECRET_KEY'])


def code_at(app, offset_steps=0, email='boss@example.com'):
    from app import security_rules as sr
    return sr.totp_at(secret_for(app, email), time.time() + 30 * offset_steps)


def enrol(app, client, email='boss@example.com'):
    """Walk through the real set-up screens. Returns the list of backup codes."""
    token = csrf_from(client)
    assert client.post('/security/2fa/start', data={'csrf': token}).status_code == 302
    page = client.get('/security').get_data(as_text=True)
    assert '<svg' in page and 'Step 1' in page
    resp = client.post('/security/2fa/confirm', data={'csrf': token, 'code': code_at(app, 0, email)})
    assert resp.status_code == 200
    return re.findall(r'\b[A-Z2-9]{5}-[A-Z2-9]{5}\b', resp.get_data(as_text=True))


def logged_in(client):
    return client.get('/security').status_code == 200


def test_login_without_2fa_still_works_and_security_page_loads(app):
    make_user(app); c = app.test_client()
    r = login(c)
    assert r.status_code == 302 and '/login/2fa' not in r.headers['Location']
    page = c.get('/security').get_data(as_text=True)
    assert 'Set up two-factor sign-in' in page and 'Push is not switched on' in page


def test_full_enrolment_login_replay_and_backup_codes(app):
    make_user(app); c = app.test_client(); login(c)
    codes = enrol(app, c)
    assert len(codes) == 8
    c.get('/logout')

    # password alone no longer signs in
    r = login(c); assert r.status_code == 302 and r.headers['Location'].endswith('/login/2fa')
    assert c.get('/security').status_code == 302            # not signed in yet
    token = csrf_from(c, '/login/2fa')

    # wrong code
    r = c.post('/login/2fa', data={'csrf': token, 'code': '000000'}); assert r.status_code == 200 and 'not correct' in r.get_data(as_text=True)
    # the code used during enrolment must not work again (replay)
    r = c.post('/login/2fa', data={'csrf': token, 'code': code_at(app, 0)}); assert r.status_code == 200
    # the next code works
    r = c.post('/login/2fa', data={'csrf': token, 'code': code_at(app, 1)}); assert r.status_code == 302
    assert logged_in(c)
    c.get('/logout')

    # backup code: works once only
    login(c); token = csrf_from(c, '/login/2fa?mode=backup')
    r = c.post('/login/2fa', data={'csrf': token, 'mode': 'backup', 'code': codes[0]}); assert r.status_code == 302 and logged_in(c)
    c.get('/logout'); login(c); token = csrf_from(c, '/login/2fa?mode=backup')
    r = c.post('/login/2fa', data={'csrf': token, 'mode': 'backup', 'code': codes[0]}); assert r.status_code == 200 and not logged_in(c)
    r = c.post('/login/2fa', data={'csrf': token, 'mode': 'backup', 'code': codes[1]}); assert r.status_code == 302


def test_lockout_after_five_wrong_codes(app):
    make_user(app); c = app.test_client(); login(c); enrol(app, c); c.get('/logout'); login(c)
    token = csrf_from(c, '/login/2fa')
    for _ in range(5):
        c.post('/login/2fa', data={'csrf': token, 'code': '111111'})
    r = c.post('/login/2fa', data={'csrf': token, 'code': code_at(app, 1)})
    assert r.status_code == 200 and 'Too many' in r.get_data(as_text=True) and not logged_in(c)


def test_pending_login_needs_csrf_and_expires(app):
    make_user(app); c = app.test_client(); login(c); enrol(app, c); c.get('/logout'); login(c)
    assert c.post('/login/2fa', data={'code': code_at(app, 1)}).status_code == 403
    with c.session_transaction() as s:
        s['2fa_ts'] = time.time() - 1000
    assert c.get('/login/2fa').status_code == 302


def test_remember_device_and_forget(app):
    make_user(app); c = app.test_client(); login(c); enrol(app, c); c.get('/logout'); login(c)
    token = csrf_from(c, '/login/2fa')
    r = c.post('/login/2fa', data={'csrf': token, 'code': code_at(app, 1), 'remember': 'yes'})
    assert r.status_code == 302 and 'at360_td' in r.headers.get('Set-Cookie', '')
    c.get('/logout')
    r = login(c); assert '/login/2fa' not in r.headers['Location'] and logged_in(c)     # trusted: no code asked
    token = csrf_from(c); c.post('/security/2fa/forget-devices', data={'csrf': token}); c.get('/logout')
    assert login(c).headers['Location'].endswith('/login/2fa')                           # asked again
    other = app.test_client(); other.set_cookie('at360_td', 'forged'); assert login(other).headers['Location'].endswith('/login/2fa')


def test_disable_needs_password_and_code(app):
    make_user(app); c = app.test_client(); login(c); enrol(app, c)
    token = csrf_from(c)
    c.post('/security/2fa/disable', data={'csrf': token, 'password': 'wrong', 'code': code_at(app, 1)})
    assert 'Turn off two-factor' in c.get('/security').get_data(as_text=True)            # still on
    c.post('/security/2fa/disable', data={'csrf': token, 'password': PW, 'code': code_at(app, 1)})
    assert 'Set up two-factor sign-in' in c.get('/security').get_data(as_text=True)      # now off


def test_account_policy_forces_enrolment_and_admin_reset(app):
    cid, _ = make_user(app)
    make_user(app, email='driver@example.com', role='customer_user', customer_id=cid)
    boss = app.test_client(); login(boss)
    token = csrf_from(boss)
    boss.post('/security/2fa/require', data={'csrf': token, 'require': 'on'})             # refused: admin not enrolled yet
    assert 'Require two-factor sign-in for everyone on this account</label>' in boss.get('/security').get_data(as_text=True)
    enrol(app, boss)
    boss.post('/security/2fa/require', data={'csrf': token, 'require': 'on'})
    # a user without 2FA is held on the security page
    drv = app.test_client(); login(drv, 'driver@example.com')
    r = drv.get('/dashboard'); assert r.status_code == 302 and r.headers['Location'].endswith('/security')
    assert drv.get('/security').status_code == 200
    # a non-admin cannot change the policy or reset anyone
    t2 = csrf_from(drv); assert drv.post('/security/2fa/require', data={'csrf': t2}).status_code == 403
    # driver enrols, is released, cannot switch it off
    enrol(app, drv, 'driver@example.com')
    assert drv.get('/dashboard').status_code != 302 or not drv.get('/dashboard').headers['Location'].endswith('/security')
    t2 = csrf_from(drv); drv.post('/security/2fa/disable', data={'csrf': t2, 'password': PW, 'code': code_at(app, 1, 'driver@example.com')})
    assert 'cannot be turned off' in drv.get('/security').get_data(as_text=True)
    # admin resets the driver (lost phone)
    from app.models import User
    with app.app_context():
        driver_id = User.query.filter_by(email='driver@example.com').first().id
    boss.post(f'/security/2fa/reset-user/{driver_id}', data={'csrf': token})
    drv2 = app.test_client(); r = login(drv2, 'driver@example.com'); assert '/login/2fa' not in r.headers['Location']
    # another customer's admin cannot reset this driver
    make_user(app, email='stranger@example.com')
    s = app.test_client(); login(s, 'stranger@example.com'); ts = csrf_from(s)
    assert s.post(f'/security/2fa/reset-user/{driver_id}', data={'csrf': ts}).status_code == 404


def test_forms_reject_missing_csrf(app):
    make_user(app); c = app.test_client(); login(c)
    for path in ('/security/2fa/start', '/security/2fa/confirm', '/security/2fa/disable', '/security/2fa/backup-codes',
                 '/security/2fa/forget-devices', '/security/2fa/require'):
        assert c.post(path, data={}).status_code == 403, path


# ------------------------------------------------------------------------------ push
SUB = {'endpoint': 'https://fcm.googleapis.com/fcm/send/abc123', 'keys': {'p256dh': 'B' + 'x' * 86, 'auth': 'a' * 22}}


def with_vapid(monkeypatch):
    from app import security_rules as sr
    priv, pub = sr.generate_vapid_keys()
    monkeypatch.setenv('VAPID_PRIVATE_KEY', priv); monkeypatch.setenv('VAPID_PUBLIC_KEY', pub)
    return pub


def post_json(c, path, body, token):
    return c.post(path, data=json.dumps(body), content_type='application/json', headers={'X-CSRF-Token': token})


def test_service_worker_route(app):
    r = app.test_client().get('/sw.js')
    assert r.status_code == 200 and r.headers['Service-Worker-Allowed'] == '/' and 'javascript' in r.headers['Content-Type']
    assert b'showNotification' in r.data


def test_push_not_configured_then_configured(app, monkeypatch):
    make_user(app); c = app.test_client(); login(c); token = csrf_from(c)
    assert c.get('/push/key').get_json()['configured'] is False
    assert post_json(c, '/push/subscribe', SUB, token).status_code == 503
    pub = with_vapid(monkeypatch)
    assert c.get('/push/key').get_json() == {'configured': True, 'key': pub}
    assert 'pushOn' in c.get('/security').get_data(as_text=True)
    assert post_json(c, '/push/subscribe', SUB, 'bad').status_code == 403
    assert post_json(c, '/push/subscribe', dict(SUB, endpoint='http://x.example/a'), token).status_code == 400
    assert post_json(c, '/push/subscribe', SUB, token).status_code == 200
    assert post_json(c, '/push/subscribe', SUB, token).status_code == 200          # idempotent
    from app.security_models import PushSubscription
    with app.app_context():
        assert PushSubscription.query.count() == 1
    assert c.get('/push/key').status_code == 200


def test_push_test_delivery_and_expired_subscription_removed(app, monkeypatch):
    from app import push_service
    from app.security_models import PushSubscription
    make_user(app); c = app.test_client(); login(c); token = csrf_from(c); with_vapid(monkeypatch)
    assert post_json(c, '/push/test', {}, token).status_code == 404                  # nothing registered
    post_json(c, '/push/subscribe', SUB, token)
    monkeypatch.setattr(push_service, 'send_one', lambda sub, payload, urgent=False: 201)
    r = post_json(c, '/push/test', {}, token); assert r.get_json()['delivered'] == 1
    monkeypatch.setattr(push_service, 'send_one', lambda sub, payload, urgent=False: 410)
    r = post_json(c, '/push/test', {}, token); assert r.get_json()['delivered'] == 0
    with app.app_context():
        assert PushSubscription.query.count() == 0                                   # 410 = gone, removed


def test_unsubscribe_only_own_device(app, monkeypatch):
    from app.security_models import PushSubscription
    cid, _ = make_user(app); make_user(app, email='b@example.com', customer_id=cid)
    with_vapid(monkeypatch)
    a = app.test_client(); login(a); ta = csrf_from(a); post_json(a, '/push/subscribe', SUB, ta)
    b = app.test_client(); login(b, 'b@example.com'); tb = csrf_from(b)
    post_json(b, '/push/unsubscribe', {'endpoint': SUB['endpoint']}, tb)
    with app.app_context():
        assert PushSubscription.query.count() == 1
    post_json(a, '/push/unsubscribe', {'endpoint': SUB['endpoint']}, ta)
    with app.app_context():
        assert PushSubscription.query.count() == 0


def test_dispatch_pushes_alarm_safety_livestock_once_and_respects_plan(app, monkeypatch):
    from datetime import datetime, timezone
    from app import db, push_service
    from app.models import Alarm, Asset, FleetFeatureDefaults, Live360SafetyEvent, LivestockAlert, LivestockFarm, Subscription, SubscriptionPlan
    from app.security_models import PushDelivery
    cid, _ = make_user(app, plan='essential'); with_vapid(monkeypatch)
    c = app.test_client(); login(c); token = csrf_from(c); post_json(c, '/push/subscribe', SUB, token)
    sent = []
    fake = lambda sub, payload, urgent=False: (sent.append(json.loads(payload)) or 201)
    with app.app_context():
        asset = Asset.query.filter_by(customer_id=cid).first()
        db.session.add(Alarm(customer_id=cid, asset_id=asset.id, severity='CRITICAL', state='OPEN', message='Battery critical'))
        row = FleetFeatureDefaults.query.filter_by(customer_id=cid).first() or FleetFeatureDefaults(customer_id=cid)
        row.push_notifications_enabled = True; db.session.add(row)
        farm = LivestockFarm(customer_id=cid, name='Farm'); db.session.add(farm); db.session.flush()
        db.session.add(LivestockAlert(customer_id=cid, farm_id=farm.id, alert_type='X', severity='WARNING', title='Check this animal', detail='d'))
        db.session.add(Live360SafetyEvent(customer_id=cid, asset_id=asset.id, device_id=1, event_type='EMERGENCY_ALERT', severity='CRITICAL',
                                          status='CONFIRMED', sampled_at=datetime.now(timezone.utc), sequence='sos-1', confidence=1))
        db.session.commit()
        push_service.dispatch_pushes(sender=fake)
        titles = sorted(p['title'] for p in sent)
        assert titles == ['Check this animal', 'SOS: Truck 1'], titles                  # alarm blocked by the essential plan
        # upgrade the plan: the alarm is now pushed, the others are not repeated
        sub = Subscription.query.filter_by(customer_id=cid).first(); sub.plan_id = SubscriptionPlan.query.filter_by(code='business').first().id; db.session.commit()
        sent.clear(); push_service.dispatch_pushes(sender=fake)
        assert [p['title'] for p in sent] == ['CRITICAL: Truck 1']
        sent.clear(); push_service.dispatch_pushes(sender=fake); assert sent == []
        assert PushDelivery.query.count() == 3


def test_dispatch_without_keys_sends_nothing_and_marks_nothing(app):
    from app import db, push_service
    from app.models import Alarm, Asset
    from app.security_models import PushDelivery
    cid, _ = make_user(app)
    with app.app_context():
        db.session.add(Alarm(customer_id=cid, asset_id=Asset.query.first().id, severity='CRITICAL', state='OPEN', message='x')); db.session.commit()
        assert push_service.dispatch_pushes() == 0 and PushDelivery.query.count() == 0
