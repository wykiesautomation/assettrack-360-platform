from datetime import timedelta

from conftest import make_user


def _session(app, user_id):
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = str(user_id)
        session['_fresh'] = True
    return client


def test_dashboard_uses_real_tracker_and_alarms(app):
    from app import db
    from app.models import Alarm, Asset, Device, Location
    from app.routes import utcnow

    customer_id, user_id = make_user(app)
    other_id, other_user_id = make_user(app, email='separate@example.test')
    stamp = utcnow()
    with app.app_context():
        a = Asset.query.filter_by(customer_id=customer_id).first()
        d = Device(customer_id=customer_id, asset_id=a.id, device_uid='FLEET-PRIMARY',
                   api_token='fixture-fleet-primary', device_type='MOBILE_WEB_TRACKER',
                   last_seen=stamp-timedelta(days=2), capabilities=['GPS'])
        alt = Device(customer_id=customer_id, asset_id=a.id, device_uid='FLEET-NO-CONTACT',
                     api_token='fixture-fleet-alt', device_type='MOBILE_WEB_TRACKER', capabilities=['GPS'])
        db.session.add_all([d, alt, Location(customer_id=customer_id, asset_id=a.id, sampled_at=stamp-timedelta(days=2),
                                             latitude=-26.7, longitude=27.8, accuracy_m=8, speed_kmh=3),
                            Alarm(customer_id=customer_id, asset_id=a.id, severity='WARNING', state='OPEN', message='Open fleet alarm'),
                            Alarm(customer_id=customer_id, asset_id=a.id, severity='WARNING', state='CLOSED', message='Closed fleet alarm'),
                            Alarm(customer_id=other_id, asset_id=a.id, severity='WARNING', state='OPEN', message='Other workspace alarm')])
        db.session.commit(); asset_id=a.id; device_id=d.id; alternate_id=alt.id
    client=_session(app,user_id)
    response=client.get('/dashboard')
    assert response.status_code == 200
    text=response.get_data(as_text=True)
    assert text.index('Fleet Brief') < text.index('Tracker map') < text.index('Recent Trips')
    assert 'GPS fix 2 days ago' in text
    assert 'Open fleet alarm' in text and 'Closed fleet alarm' not in text and 'Other workspace alarm' not in text
    assert '1 device has delayed, stale or unconfirmed contact' in text
    assert 'No validated journeys' in text
    response=client.get(f'/dashboard?device_id={alternate_id}')
    assert response.status_code==200 and f'data-device="{alternate_id}"' in response.get_data(as_text=True)
    url=f'/asset/{asset_id}/safety-twin?device_id={device_id}&format=snapshot'
    payload=client.get(url)
    assert payload.cache_control.no_store and payload.get_json()['connectivity']=='OFFLINE'
    foreign_client=_session(app,other_user_id)
    assert foreign_client.get(url).status_code==404
    assert foreign_client.get(f'/dashboard?device_id={device_id}').status_code==404
    assert 'No GPS tracker to show' in foreign_client.get('/dashboard').get_data(as_text=True)


def test_dashboard_shows_validated_journey(app):
    from app import db
    from app.models import Asset, Device, Location
    from app.routes import utcnow

    customer_id, user_id=make_user(app)
    stamp=utcnow()-timedelta(minutes=10)
    with app.app_context():
        a=Asset.query.filter_by(customer_id=customer_id).first()
        db.session.add(Device(customer_id=customer_id, asset_id=a.id, device_uid='FLEET-JOURNEY', api_token='fixture-fleet-journey',
                              device_type='MOBILE_WEB_TRACKER', last_seen=stamp, capabilities=['GPS']))
        for index in range(9):
            db.session.add(Location(customer_id=customer_id, asset_id=a.id, sampled_at=stamp+timedelta(seconds=index*15),
                                    latitude=-26.7+index*.0012, longitude=27.8, accuracy_m=8, speed_kmh=32))
        db.session.commit()
    response=_session(app,user_id).get('/dashboard')
    assert response.status_code==200
    text=response.get_data(as_text=True)
    assert 'class="fh-trip-list"' in text and 'Possible address unavailable' in text
