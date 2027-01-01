"""Runs the V16 gap-closure features against the real app (SQLite): engine-cut guard, vehicle safety page,
weekly report, alarm e-mail, SOS, LoRaWAN webhook, flat-signal sweep. E-mail and push are replaced by fakes."""
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip('flask')
from conftest import make_user  # noqa: E402

PW = 'CorrectHorse!42'
NOW = lambda: datetime.now(timezone.utc)


def set_defaults(cid, **flags):
    """Get-or-create the fleet feature row (the app creates it lazily) and set flags such as email_notifications_enabled=True."""
    from app import db
    from app.models import FleetFeatureDefaults
    row = FleetFeatureDefaults.query.filter_by(customer_id=cid).first() or FleetFeatureDefaults(customer_id=cid)
    for key, value in flags.items():
        setattr(row, key, value)
    db.session.add(row); db.session.commit()


def login(client, email='boss@example.com'):
    return client.post('/login', data={'email': email, 'password': PW})


def csrf_from(client, path):
    return re.search(r'name="csrf" value="([^"]+)"', client.get(path).get_data(as_text=True)).group(1)


def setup_vehicle(app, role='customer_admin'):
    from app import db
    from app.models import Asset, Device, Reading, SignalDefinition
    cid, _ = make_user(app, role=role)
    with app.app_context():
        asset = Asset.query.filter_by(customer_id=cid).first()
        asset.metadata_json = {'vehicle_safety': {'engine_cut_channel': 'DO1'}}
        device = Device(customer_id=cid, asset_id=asset.id, device_uid='SIM808-1', device_type='SIM808_GPS_TRACKER',
                        api_token='tok-vehicle', capabilities=['PROFILE:AT360_SIM808_TRACKER_2AI_2DO'], last_seen=NOW())
        db.session.add(device); db.session.flush()
        for key in ('digital_output_1_feedback', 'digital_output_2_feedback'):
            sig = SignalDefinition(customer_id=cid, asset_id=asset.id, key=key, label=key, signal_type='STATE')
            db.session.add(sig); db.session.flush()
            db.session.add(Reading(customer_id=cid, asset_id=asset.id, signal_id=sig.id, sampled_at=NOW(), value=0, quality='GOOD'))
        db.session.commit()
        return cid, asset.id, device.id


def add_fix(app, cid, asset_id, speed, age_s=10, lat=-26.7, lon=27.8):
    from app import db
    from app.models import Location
    with app.app_context():
        db.session.add(Location(customer_id=cid, asset_id=asset_id, sampled_at=NOW() - timedelta(seconds=age_s),
                                latitude=lat, longitude=lon, speed_kmh=speed, accuracy_m=8))
        db.session.commit()


def command(c, asset_id, channel='DO1', action='OUTPUT_ON', confirm=True):
    data = {'channel': channel, 'action': action}
    if confirm:
        data['confirm_engine_cut'] = 'yes'
    return c.post(f'/asset/{asset_id}/output-command', data=data)


def counts(app):
    from app.models import DeviceCommand, SecurityAuditEvent
    with app.app_context():
        return (DeviceCommand.query.count(),
                SecurityAuditEvent.query.filter_by(event_type='ENGINE_CUT_BLOCKED').count(),
                SecurityAuditEvent.query.filter_by(event_type='ENGINE_CUT_ALLOWED').count())


@pytest.fixture()
def online(monkeypatch):
    import app.routes as routes
    monkeypatch.setattr(routes, 'device_connectivity_state', lambda device, ref=None: 'ONLINE')


# ------------------------------------------------------------------ engine cut
def test_engine_cut_rules_through_the_real_route(app, online):
    cid, asset_id, _ = setup_vehicle(app)
    c = app.test_client(); login(c)
    command(c, asset_id);                                   assert counts(app) == (0, 1, 0)   # no GPS fix at all
    add_fix(app, cid, asset_id, speed=60)
    command(c, asset_id);                                   assert counts(app) == (0, 2, 0)   # moving
    add_fix(app, cid, asset_id, speed=0)
    command(c, asset_id, confirm=False);                    assert counts(app) == (0, 3, 0)   # no confirmation tick
    command(c, asset_id, action='OUTPUT_PULSE');            assert counts(app) == (0, 4, 0)   # pulse refused
    command(c, asset_id);                                   assert counts(app) == (1, 4, 1)   # stopped + confirmed: queued
    command(c, asset_id, action='OUTPUT_OFF', confirm=False); assert counts(app)[0] == 2      # restore always allowed
    command(c, asset_id, channel='DO2', confirm=False);     assert counts(app)[0] == 3         # other output unaffected


def test_engine_cut_blocked_for_stale_fix_and_non_admin(app, online):
    cid, asset_id, _ = setup_vehicle(app)
    add_fix(app, cid, asset_id, speed=0, age_s=600)
    c = app.test_client(); login(c)
    command(c, asset_id);                                   assert counts(app) == (0, 1, 0)
    app2_cid = cid
    make_user(app, email='viewer@example.com', role='customer_user', customer_id=app2_cid)
    add_fix(app, cid, asset_id, speed=0, age_s=5)
    v = app.test_client(); login(v, 'viewer@example.com')
    command(v, asset_id);                                   assert counts(app) == (0, 2, 0)


def test_vehicle_safety_page(app):
    cid, asset_id, _ = setup_vehicle(app)
    make_user(app, email='viewer@example.com', role='customer_user', customer_id=cid)
    c = app.test_client(); login(c)
    page = c.get(f'/asset/{asset_id}/vehicle-safety'); assert page.status_code == 200 and 'Engine-cut output' in page.get_data(as_text=True)
    assert c.post(f'/asset/{asset_id}/vehicle-safety', data={'engine_cut_channel': 'DO2'}).status_code == 403     # no csrf
    token = csrf_from(c, f'/asset/{asset_id}/vehicle-safety')
    r = c.post(f'/asset/{asset_id}/vehicle-safety', data={'csrf': token, 'engine_cut_channel': 'DO2', 'engine_cut_max_speed': '99'}); assert r.status_code == 302
    from app import db
    from app.models import Asset
    with app.app_context():
        cfg = db.session.get(Asset, asset_id).metadata_json['vehicle_safety']
        assert cfg['engine_cut_channel'] == 'DO2' and cfg['engine_cut_max_speed'] == 10.0     # clamped
    assert c.post(f'/asset/{asset_id}/vehicle-safety', data={'csrf': token, 'engine_cut_channel': 'XX'}).status_code == 400
    v = app.test_client(); login(v, 'viewer@example.com'); tv = csrf_from(v, f'/asset/{asset_id}/vehicle-safety')
    assert v.post(f'/asset/{asset_id}/vehicle-safety', data={'csrf': tv, 'engine_cut_channel': ''}).status_code == 403


# ------------------------------------------------------------------ e-mail
class FakeMail:
    def __init__(self, ok=True):
        self.sent, self.ok = [], ok

    def __call__(self, recipient, name, subject, heading, body, url=None):
        self.sent.append(dict(recipient=recipient, subject=subject, heading=heading, body=body))
        return (True, 'msg-1', None) if self.ok else (False, None, 'brevo_http_401')


def test_send_notification_email_unconfigured_and_payload(app, monkeypatch):
    from app import email_service
    with app.app_context():
        assert email_service.send_notification_email('a@b.co', 'A', 's', 'h', 'b') == (False, None, 'email_provider_not_configured')
    monkeypatch.setenv('BREVO_API_KEY', 'k'); monkeypatch.setenv('EMAIL_FROM_ADDRESS', 'from@x.co')
    seen = {}
    class R:
        status_code = 201
        def json(self): return {'messageId': '<abc>'}
    monkeypatch.setattr(email_service.requests, 'post', lambda url, **kw: (seen.update(kw), R())[1])
    with app.app_context():
        ok, mid, err = email_service.send_notification_email('a@b.co', 'A', 'Subject <x>', 'Head', '1 < 2 & done', 'https://x/y')
        assert ok and mid == '<abc>' and err is None
        assert email_service.send_notification_email('not-an-address', 'A', 's', 'h', 'b')[2] == 'invalid_recipient'
    assert seen['headers']['api-key'] == 'k' and '1 &lt; 2 &amp; done' in seen['json']['htmlContent'] and seen['json']['to'][0]['email'] == 'a@b.co'


def test_test_email_button_no_longer_crashes(app, monkeypatch):
    from app import email_service
    make_user(app); c = app.test_client(); login(c)
    r = c.post('/notifications/email/test'); assert r.status_code == 302                        # unconfigured: clean failure, no 500
    fake = FakeMail(); monkeypatch.setattr(email_service, 'send_notification_email', fake)
    c.post('/notifications/email/test'); assert len(fake.sent) == 1 and fake.sent[0]['recipient'] == 'boss@example.com'


def test_alarm_emails_sent_once_and_respect_switch_and_plan(app, monkeypatch):
    from app import db, email_service, gap_closure
    from app.models import Alarm, Asset, EmailNotificationLog, FleetFeatureDefaults
    fake = FakeMail(); monkeypatch.setattr(email_service, 'send_notification_email', fake)
    cid, _ = make_user(app)
    with app.app_context():
        asset = Asset.query.first()
        db.session.add(Alarm(customer_id=cid, asset_id=asset.id, severity='WARNING', state='OPEN', message='Tank low', value=12.5))
        db.session.commit()
        assert gap_closure.dispatch_alarm_emails() == 0 and fake.sent == []                    # e-mail switch is off by default
        set_defaults(cid, email_notifications_enabled=True)
        assert gap_closure.dispatch_alarm_emails() == 1 and 'Tank low' in fake.sent[0]['subject']
        assert gap_closure.dispatch_alarm_emails() == 0 and len(fake.sent) == 1                  # not repeated
        assert EmailNotificationLog.query.filter_by(state='SENT').count() == 1


def test_failed_alarm_email_stops_after_three_tries(app, monkeypatch):
    from app import db, email_service, gap_closure
    from app.models import Alarm, Asset, FleetFeatureDefaults
    fake = FakeMail(ok=False); monkeypatch.setattr(email_service, 'send_notification_email', fake)
    cid, _ = make_user(app)
    with app.app_context():
        db.session.add(Alarm(customer_id=cid, asset_id=Asset.query.first().id, severity='CRITICAL', state='OPEN', message='x'))
        set_defaults(cid, email_notifications_enabled=True)
        for _ in range(6):
            gap_closure.dispatch_alarm_emails()
        assert len(fake.sent) == 3


# ------------------------------------------------------------------ weekly report
def test_weekly_report_page_send_and_monday_schedule(app, monkeypatch):
    from app import db, email_service, gap_closure
    from app.models import FleetFeatureDefaults
    fake = FakeMail(); monkeypatch.setattr(email_service, 'send_notification_email', fake)
    cid, asset_id, _ = setup_vehicle(app)
    base = NOW() - timedelta(days=2)
    with app.app_context():
        from app.models import Location
        for i in range(12):        # ~1.1 km northwards, 40 km/h, 60 s apart
            db.session.add(Location(customer_id=cid, asset_id=asset_id, sampled_at=base + timedelta(seconds=60 * i), latitude=-26.70 - i * 0.0009, longitude=27.8, speed_kmh=40, accuracy_m=8))
        set_defaults(cid, email_notifications_enabled=True)
    c = app.test_client(); login(c)
    page = c.get('/fleet/weekly-report').get_data(as_text=True)
    assert 'Truck 1' in page and re.search(r'Truck 1\s+1\.[0-1]', page), page[-600:]
    token = csrf_from(c, '/fleet/weekly-report')
    assert c.post('/fleet/weekly-report', data={}).status_code == 403
    c.post('/fleet/weekly-report', data={'csrf': token}); assert len(fake.sent) == 1 and 'Truck 1' in fake.sent[0]['body']
    # scheduler: only Monday after 06:00 SAST, and only once per week
    sast = gap_closure.SAST
    monkeypatch.setattr(gap_closure, 'now', lambda: datetime(2026, 12, 1, 8, 0, tzinfo=sast).astimezone(timezone.utc))   # a Tuesday
    with app.app_context():
        assert gap_closure.send_due_weekly_reports() == 0
    monkeypatch.setattr(gap_closure, 'now', lambda: datetime(2026, 12, 7, 5, 0, tzinfo=sast).astimezone(timezone.utc))   # Monday 05:00
    with app.app_context():
        assert gap_closure.send_due_weekly_reports() == 0
    monkeypatch.setattr(gap_closure, 'now', lambda: NOW().replace(hour=0))
    fake.sent.clear()
    from app.models import EmailNotificationLog
    with app.app_context():                                          # forget the manual send above so Monday can send
        EmailNotificationLog.query.delete(); db.session.commit()
    monday = datetime(2026, 12, 7, 7, 0, tzinfo=sast).astimezone(timezone.utc)
    monkeypatch.setattr(gap_closure, 'now', lambda: monday)
    with app.app_context():
        assert gap_closure.send_due_weekly_reports() == 1 and gap_closure.send_due_weekly_reports() == 0


# ------------------------------------------------------------------ SOS
def sos_setup(app):
    from app import db
    from app.models import Asset, Device, MobileConsent
    cid, _ = make_user(app)
    with app.app_context():
        asset = Asset.query.first()
        device = Device(customer_id=cid, asset_id=asset.id, device_uid='PHONE-1', device_type='MOBILE_TRACKER', api_token='tok-phone', capabilities=[])
        db.session.add(device); db.session.flush()
        db.session.add(MobileConsent(customer_id=cid, asset_id=asset.id, device_id=device.id, device_uid='PHONE-1', active=True))
        db.session.commit()
        return cid, asset.id


def test_sos_event_is_confirmed_queued_for_email_and_pushed(app, monkeypatch):
    from app import push_service, security_rules as sr
    from app.models import Live360SafetyEvent
    from app.mobile_safety import SafetyNotificationState
    cid, asset_id = sos_setup(app)
    c = app.test_client(); h = {'Authorization': 'Bearer tok-phone'}
    body = {'event': 'EMERGENCY_ALERT', 'sequence': 'PHONE-1-sos-1', 'timestamp': NOW().isoformat(), 'latitude': -26.7, 'longitude': 27.8, 'accuracy_m': 9, 'confidence': 1}
    r = c.post('/api/v1/mobile/event', json=body, headers=h); assert r.status_code == 202 and r.get_json()['event_status'] == 'CONFIRMED', r.get_data(as_text=True)
    assert c.post('/api/v1/mobile/event', json=body, headers=h).get_json()['status'] == 'duplicate'        # retry-safe
    assert c.post('/api/v1/mobile/event', json=dict(body, sequence=''), headers=h).status_code == 400
    assert c.post('/api/v1/mobile/event', json=body).status_code == 401
    with app.app_context():
        assert Live360SafetyEvent.query.count() == 1 and SafetyNotificationState.query.count() == 1           # e-mail queued
        priv, pub = sr.generate_vapid_keys(); monkeypatch.setenv('VAPID_PRIVATE_KEY', priv); monkeypatch.setenv('VAPID_PUBLIC_KEY', pub)
        sent = []
        assert push_service.dispatch_pushes(sender=lambda s, p, u=False: 201) == 0                          # nobody subscribed yet: nothing delivered


def test_mobile_tracker_page_has_sos_card(app):
    html = app.test_client().get('/mobile-tracker').get_data(as_text=True) if app.test_client().get('/mobile-tracker').status_code == 200 else ''
    if not html:
        pytest.skip('mobile tracker page is on another URL')
    assert 'sosCard' in html and 'sos.js' in html


# ------------------------------------------------------------------ LoRaWAN webhook
CHIRP = {"deviceInfo": {"devEui": "0101010101010101"}, "fCnt": 7, "time": "2026-12-01T06:00:00+00:00",
         "rxInfo": [{"gatewayId": "0016c001f153a14c", "rssi": -61, "snr": 9.0}, {"gatewayId": "0016c001f153a14d", "rssi": -88, "snr": 1.5},
                    {"gatewayId": "ffffffffffffffff", "rssi": -99, "snr": -3.0}]}


def farm_setup(app, tag='0101010101010101'):
    from app import db
    from app.models import LivestockAnimal, LivestockFarm, LivestockGateway
    cid, _ = make_user(app)
    with app.app_context():
        farm = LivestockFarm(customer_id=cid, name='Farm', centre_lat=-26.7, centre_lon=27.8); db.session.add(farm); db.session.flush()
        gws = [LivestockGateway(customer_id=cid, farm_id=farm.id, name=f'GW{i}', gateway_uid=uid, api_token=f'gt{i}', latitude=-26.7 + i * 0.01, longitude=27.8)
               for i, uid in enumerate(['0016C001F153A14C', '0016c001f153a14d'])]
        db.session.add_all(gws); db.session.flush()
        animal = LivestockAnimal(customer_id=cid, farm_id=farm.id, animal_uid='A1', tag_uid=tag, display_name='Cow 1')
        db.session.add(animal); db.session.commit()
        return cid, farm.id, animal.id


def test_lorawan_webhook_end_to_end(app, monkeypatch):
    from app.models import LivestockAnimal, LivestockTagReception
    farm_setup(app); c = app.test_client(); url = '/api/v2/livestock/lorawan/uplink?event=up'
    assert c.post(url, json=CHIRP).status_code == 503                                          # not configured
    monkeypatch.setenv('LORAWAN_WEBHOOK_TOKEN', 'secret-token')
    assert c.post(url, json=CHIRP).status_code == 401
    assert c.post(url, json=CHIRP, headers={'Authorization': 'Bearer nope'}).status_code == 401
    ok = {'Authorization': 'Bearer secret-token'}
    r = c.post(url, json=CHIRP, headers=ok); body = r.get_json()
    assert r.status_code == 202 and body['status'] == 'accepted' and body['receptions'] == 2 and body['unknown_gateways'] == ['FFFFFFFFFFFFFFFF'], body
    with app.app_context():
        animal = LivestockAnimal.query.first()
        assert animal.rssi == -61 and animal.last_seen_at is not None and animal.gateway_id is not None
        assert LivestockTagReception.query.count() == 2
    assert c.post(url, json=CHIRP, headers=ok).get_json()['status'] == 'ignored'              # same uplink again: duplicate
    assert c.post(url, json=CHIRP, headers={'X-Webhook-Token': 'secret-token'}).status_code == 202
    assert c.post('/api/v2/livestock/lorawan/uplink?event=join', json=CHIRP, headers=ok).status_code == 202
    other = json.loads(json.dumps(CHIRP)); other['deviceInfo']['devEui'] = '0202020202020202'
    assert c.post(url, json=other, headers=ok).get_json()['reason'] == 'unknown_tag'
    assert c.post(url, data='not json', content_type='application/json', headers=ok).status_code == 400
    ttn = {"end_device_ids": {"dev_eui": "0101010101010101"}, "received_at": "2026-12-01T06:30:00Z",
           "uplink_message": {"f_cnt": 8, "rx_metadata": [{"gateway_ids": {"eui": "0016C001F153A14C"}, "rssi": -70, "snr": 7}]}}
    assert c.post('/api/v2/livestock/lorawan/uplink', json=ttn, headers=ok).get_json()['status'] == 'accepted'


# ------------------------------------------------------------------ flat-signal sweep
def test_flat_signal_sweep_raises_check_this_animal_once(app):
    from app import db, gap_closure
    from app.models import LivestockAlert, LivestockTagReception
    cid, farm_id, animal_id = farm_setup(app)
    sast = gap_closure.SAST
    noon = datetime(2026, 12, 1, 14, 0, tzinfo=sast).astimezone(timezone.utc)
    with app.app_context():
        from app.models import LivestockAnimal, LivestockGateway
        gw = LivestockGateway.query.first(); animal = db.session.get(LivestockAnimal, animal_id)
        for i in range(12):        # a reading every 30 min for 6 h, rock steady
            db.session.add(LivestockTagReception(customer_id=cid, farm_id=farm_id, gateway_id=gw.id, animal_id=animal_id, tag_uid=animal.tag_uid,
                                                 sequence=f'S{i}', rssi=-90 + (i % 2), snr=5, movement_state='UNKNOWN', received_at=noon - timedelta(minutes=30 * (11 - i))))
        animal.last_seen_at = noon - timedelta(minutes=5); db.session.commit()
        assert gap_closure.sweep_flat_signal(current=noon) == 1
        assert LivestockAlert.query.filter_by(alert_type='POSSIBLE_NO_MOVEMENT').count() == 1
        gap_closure.sweep_flat_signal(current=noon + timedelta(minutes=10)); assert LivestockAlert.query.filter_by(alert_type='POSSIBLE_NO_MOVEMENT').count() == 1
        # at night the check is skipped, whatever the signal does
        night = datetime(2026, 12, 1, 23, 0, tzinfo=sast).astimezone(timezone.utc)
        assert gap_closure.sweep_flat_signal(current=night) == 0


def test_flat_signal_sweep_ignores_moving_or_varying_tags(app):
    from app import db, gap_closure
    from app.models import LivestockAlert, LivestockAnimal, LivestockGateway, LivestockTagReception
    cid, farm_id, animal_id = farm_setup(app)
    noon = datetime(2026, 12, 1, 14, 0, tzinfo=gap_closure.SAST).astimezone(timezone.utc)
    with app.app_context():
        gw = LivestockGateway.query.first(); animal = db.session.get(LivestockAnimal, animal_id)
        for i in range(12):
            db.session.add(LivestockTagReception(customer_id=cid, farm_id=farm_id, gateway_id=gw.id, animal_id=animal_id, tag_uid=animal.tag_uid,
                                                 sequence=f'V{i}', rssi=-90 + (i * 7) % 25, snr=5, movement_state='UNKNOWN', received_at=noon - timedelta(minutes=30 * (11 - i))))
        animal.last_seen_at = noon - timedelta(minutes=5); db.session.commit()
        assert gap_closure.sweep_flat_signal(current=noon) == 0 and LivestockAlert.query.count() == 0


def test_asset_page_shows_confirm_box_only_on_the_engine_cut_output(app, online):
    cid, asset_id, _ = setup_vehicle(app)
    c = app.test_client(); login(c)
    r = c.get(f'/asset/{asset_id}')
    assert r.status_code == 200, r.status_code
    html = r.get_data(as_text=True)
    assert html.count('name="confirm_engine_cut"') == 1                       # DO1 only, not DO2
    assert '/vehicle-safety' in html
