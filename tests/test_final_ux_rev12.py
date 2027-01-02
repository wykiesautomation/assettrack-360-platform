from conftest import make_user
from test_fleet_dashboard_rev05 import _session


def test_android_new_tracking_asset(app):
    from app.models import Asset, MobileTrackerRegistration
    cid, uid = make_user(app)
    client = _session(app, uid)
    assert client.get('/devices/connect').status_code == 200
    response = client.post('/devices/connect', data=dict(device_kind='ANDROID_PHONE', asset_mode='new', asset_name='Test van'))
    assert response.status_code == 302
    with app.app_context():
        a = Asset.query.filter_by(customer_id=cid, name='Test van').one()
        assert a.asset_type == 'TRACKER'
        assert MobileTrackerRegistration.query.filter_by(customer_id=cid, asset_id=a.id).count() == 1


def test_delete_only_empty_asset_in_own_workspace(app):
    from app import db
    from app.models import Asset, Location
    from app.routes import utcnow
    cid, uid = make_user(app)
    other, _ = make_user(app, email='separate@example.test')
    with app.app_context():
        old = Asset.query.filter_by(customer_id=cid).one()
        foreign = Asset.query.filter_by(customer_id=other).one()
        empty = Asset(customer_id=cid, site_id=old.site_id, name='Empty test', asset_type='TRACKER')
        db.session.add_all([empty, Location(customer_id=cid, asset_id=old.id, sampled_at=utcnow(), latitude=-26.0, longitude=27.0)])
        db.session.commit()
        aid, oid, fid, old_name, foreign_name = empty.id, old.id, foreign.id, old.name, foreign.name
    client = _session(app, uid)
    assert client.get('/asset-device-setup').status_code == 200
    with client.session_transaction() as session:
        token = session['setup_delete_token']
    path = '/asset-device-setup/delete-empty-asset'
    def submit(asset_id, name, setup_token=token):
        return client.post(path, headers={'Accept': 'application/json'}, data=dict(asset_id=asset_id, confirm_name=name, confirm_word='DELETE', confirm_delete='yes', setup_token=setup_token))
    assert submit(aid, 'Empty test', 'wrong').status_code == 400
    assert submit(fid, foreign_name).status_code == 404
    assert submit(oid, old_name).status_code == 409
    assert submit(aid, 'Empty test').status_code == 200
    with app.app_context():
        assert db.session.get(Asset, aid) is None
        assert db.session.get(Asset, oid) is not None
        assert db.session.get(Asset, fid) is not None
        assert Location.query.filter_by(asset_id=oid).count() == 1
