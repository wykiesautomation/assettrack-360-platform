import pytest
from conftest import make_user
from test_fleet_dashboard_rev05 import _session


@pytest.mark.parametrize('enabled,role,status', [(False,'customer_admin',200), (True,'customer_admin',409), (False,'viewer',403)])
def test_unlinked_device_cleanup(app, enabled, role, status):
    from app import db
    from app.models import Asset, Device, DeviceChannelAssignment, Location, SignalDefinition, SignalTrendPolicy
    from app.routes import utcnow
    cid, uid = make_user(app, role=role)
    other_cid, _ = make_user(app, email='elsewhere@example.test')
    with app.app_context():
        db.session.connection().exec_driver_sql('PRAGMA foreign_keys=ON')
        assert db.session.connection().exec_driver_sql('PRAGMA foreign_keys').scalar() == 1
        survivor = Asset.query.filter_by(customer_id=cid).one()
        foreign = Asset.query.filter_by(customer_id=other_cid).one()
        target = Asset(customer_id=cid,site_id=survivor.site_id,name='JANE test',asset_type='TRACKER')
        device = Device(customer_id=cid,device_uid='TEST-PHONE',api_token='fixture-token',active=True)
        db.session.add_all([target,device]); db.session.flush()
        sig = SignalDefinition(customer_id=cid,asset_id=target.id,key='gps',label='Position',signal_type='LOCATION')
        keep_sig = SignalDefinition(customer_id=cid,asset_id=survivor.id,key='gps',label='Preserve',signal_type='LOCATION')
        db.session.add_all([sig,keep_sig]); db.session.flush()
        old = DeviceChannelAssignment(customer_id=cid,device_id=device.id,asset_id=target.id,signal_id=sig.id,channel_key='app-gps',direction='INPUT',enabled=enabled)
        keep = DeviceChannelAssignment(customer_id=cid,device_id=device.id,asset_id=survivor.id,signal_id=keep_sig.id,channel_key='keep',direction='INPUT',enabled=True)
        trend=SignalTrendPolicy(customer_id=cid,device_id=device.id,signal_id=sig.id,enabled=False)
        db.session.add_all([old,keep,trend]+[Location(customer_id=cid,asset_id=a.id,sampled_at=utcnow(),latitude=-26,longitude=27) for a in (target,survivor)])
        db.session.commit()
        aid,did,sid,old_id,keep_id,tid,survivor_id,foreign_id=(target.id,device.id,sig.id,old.id,keep.id,trend.id,survivor.id,foreign.id)
    client = _session(app,uid)
    with client.session_transaction() as sess:
        sess['setup_delete_token']='fixture-confirm-token'
    form=dict(setup_token='fixture-confirm-token',asset_id=aid,confirm_name='JANE test',confirm_word='DELETE',confirm_purge='PERMANENT_DELETE')
    path='/asset-device-setup/delete-asset-and-history'
    if role=='customer_admin':
        assert client.post(path,data={**form,'asset_id':foreign_id}).status_code==404
    response=client.post(path,data=form)
    assert response.status_code==status, response.get_data(as_text=True)
    if status==409:
        assert all(word in response.json['error'] for word in ('TEST-PHONE','app-gps','Position'))
    with app.app_context():
        for model, ident in ((Asset,aid),(SignalDefinition,sid),(DeviceChannelAssignment,old_id),(SignalTrendPolicy,tid)):
            assert (db.session.get(model,ident) is None)==(status==200)
        assert Location.query.filter_by(asset_id=aid).count()==int(status!=200)
        assert db.session.get(Device,did).active
        assert db.session.get(DeviceChannelAssignment,keep_id).enabled
        assert db.session.get(Asset,foreign_id) is not None
        assert Location.query.filter_by(asset_id=survivor_id).count()==1
