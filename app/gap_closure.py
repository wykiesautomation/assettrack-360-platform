"""Gap-closure features for AssetTrack 360 (Flask glue around the pure rule modules).

* Engine-cut guard for output commands (speed lock, confirmation, admin only, audit)
* Vehicle Safety settings page
* Alarm e-mail dispatcher (alarms were created but never e-mailed) and weekly fleet report
* LoRaWAN uplink webhook (ChirpStack v4 / The Things Stack v3) feeding the livestock estimator
* Flat-signal "check this animal" sweep for livestock tags

The worker (scripts/motion_safety_worker.py) calls dispatch_alarm_emails(), send_due_weekly_reports()
and sweep_flat_signal().
"""
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

from . import db
from . import fleet_rules as fr
from . import livestock_rules as lr
from .models import (Alarm, Asset, EmailNotificationLog, Live360SafetyEvent, LivestockAnimal, LivestockFarm,
                     LivestockGateway, LivestockTagReception, Location, SecurityAuditEvent, WorkspaceProfile,
                     Customer)

gap_bp = Blueprint('gap_closure', __name__)
SAST = ZoneInfo('Africa/Johannesburg')
ADMIN_ROLES = ('customer_admin', 'platform_admin')


def now():
    return datetime.now(timezone.utc)


def aware(value):
    return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


def _csrf():
    if 'gap_csrf' not in session:
        session['gap_csrf'] = secrets.token_urlsafe(32)
    return session['gap_csrf']


def _csrf_ok():
    sent, expected = str(request.form.get('csrf') or ''), str(session.get('gap_csrf') or '')
    return bool(sent and expected) and secrets.compare_digest(sent, expected)   # an empty token must never match


def _vehicle_cfg(asset):
    return dict((asset.metadata_json or {}).get('vehicle_safety') or {})


@gap_bp.app_context_processor
def _template_helpers():
    # Used by asset.html to show the "confirm engine cut" tick box on the right output only.
    return {'engine_cut_channel': lambda asset: _vehicle_cfg(asset).get('engine_cut_channel') if asset else None}


# --------------------------------------------------------------------------- engine cut
def engine_cut_guard(asset, device, channel, action, form):
    """Returns (allowed, reason). Called from create_output_command before a command is queued."""
    cfg = _vehicle_cfg(asset)
    cut_channel = cfg.get('engine_cut_channel')
    if not cut_channel or str(channel).upper() != str(cut_channel).upper():
        return True, ''
    latest = Location.query.filter_by(customer_id=asset.customer_id, asset_id=asset.id) \
        .order_by(Location.sampled_at.desc()).first()
    speed = float(latest.speed_kmh or 0) if latest else None
    age = (now() - aware(latest.sampled_at)).total_seconds() if latest and latest.sampled_at else None
    try:
        max_speed = max(0.0, min(10.0, float(cfg.get('engine_cut_max_speed', fr.ENGINE_CUT_MAX_SPEED_KMH))))
    except (TypeError, ValueError):
        max_speed = fr.ENGINE_CUT_MAX_SPEED_KMH
    allowed, reason = fr.engine_cut_decision(action, channel, cut_channel, current_user.role,
                                             form.get('confirm_engine_cut') == 'yes', speed, age, max_speed)
    if str(action).upper() != 'OUTPUT_OFF':
        db.session.add(SecurityAuditEvent(
            customer_id=asset.customer_id, asset_id=asset.id, device_id=getattr(device, 'id', None),
            event_type='ENGINE_CUT_ALLOWED' if allowed else 'ENGINE_CUT_BLOCKED', actor_type='USER',
            actor_id=current_user.id, safe_summary=f'{channel} {action}: {reason}'[:500],
            source_ip=request.remote_addr))
        db.session.commit()
    return allowed, reason


@gap_bp.route('/asset/<int:asset_id>/vehicle-safety', methods=['GET', 'POST'])
@login_required
def vehicle_safety(asset_id):
    asset = Asset.query.filter_by(id=asset_id, customer_id=current_user.customer_id).first_or_404()
    cfg = _vehicle_cfg(asset)
    if request.method == 'POST':
        if current_user.role not in ADMIN_ROLES:
            abort(403)
        if not _csrf_ok():
            abort(403)
        channel = request.form.get('engine_cut_channel', '').strip().upper()
        if channel not in ('', 'DO1', 'DO2'):
            abort(400)
        try:
            max_speed = max(0.0, min(10.0, float(request.form.get('engine_cut_max_speed') or 5)))
        except ValueError:
            abort(400)
        cfg.update({'engine_cut_channel': channel or None, 'engine_cut_max_speed': max_speed})
        meta = dict(asset.metadata_json or {})
        meta['vehicle_safety'] = cfg
        asset.metadata_json = meta
        db.session.add(SecurityAuditEvent(customer_id=asset.customer_id, asset_id=asset.id,
                                          event_type='VEHICLE_SAFETY_SETTINGS_CHANGED', actor_type='USER',
                                          actor_id=current_user.id,
                                          safe_summary=f'engine_cut_channel={channel or "none"} max_speed={max_speed}',
                                          source_ip=request.remote_addr))
        db.session.commit()
        flash('Vehicle safety settings saved.', 'ok')
        return redirect(url_for('gap_closure.vehicle_safety', asset_id=asset.id))
    return render_template('vehicle_safety.html', asset=asset, cfg=cfg, csrf=_csrf(),
                           can_manage=current_user.role in ADMIN_ROLES,
                           default_max_speed=fr.ENGINE_CUT_MAX_SPEED_KMH)


# --------------------------------------------------------------------------- e-mail
def _recipient(customer_id):
    profile = WorkspaceProfile.query.filter_by(customer_id=customer_id).first()
    return ((profile.contact_email if profile else None) or (profile.billing_email if profile else None) or '').strip()


def dispatch_alarm_emails(limit=20):
    """E-mail each new OPEN WARNING/CRITICAL alarm once (opened in the last 24 h).

    Respects the existing per-asset e-mail feature switch (plan + fleet defaults). Rows that
    _queue_balance_notification left in QUEUED state are reused instead of duplicated.
    Known limit: an alarm row that is re-opened after recovery keeps its original opened_at and
    is not e-mailed again.
    """
    from .email_service import send_notification_email
    from .security_privacy import effective_features
    cutoff = now() - timedelta(hours=24)
    alarms = Alarm.query.filter(Alarm.state == 'OPEN', Alarm.severity.in_(('WARNING', 'CRITICAL')),
                                Alarm.opened_at >= cutoff).order_by(Alarm.opened_at).limit(200).all()
    sent = 0
    for alarm in alarms:
        if sent >= limit:
            break
        logs = EmailNotificationLog.query.filter_by(alarm_id=alarm.id).all()
        if any(x.state == 'SENT' for x in logs) or sum(1 for x in logs if x.state == 'FAILED') >= 3:
            continue
        asset = db.session.get(Asset, alarm.asset_id)
        if not asset or not effective_features(asset).get('email_notifications'):
            continue
        recipient = _recipient(alarm.customer_id)
        if not recipient:
            continue
        subject = f'{alarm.severity}: {alarm.message} - {asset.name}'[:240]
        row = next((x for x in logs if x.state == 'QUEUED'), None)
        if row is None:
            row = EmailNotificationLog(customer_id=alarm.customer_id, asset_id=asset.id, alarm_id=alarm.id,
                                       recipient=recipient, subject=subject, severity=alarm.severity, state='QUEUED')
            db.session.add(row)
            db.session.flush()
        ok, message_id, error = send_notification_email(
            row.recipient, None, row.subject, f'{alarm.severity} alarm on {asset.name}',
            f'{alarm.message}\nValue: {alarm.value if alarm.value is not None else "n/a"}\nOpened: {aware(alarm.opened_at):%Y-%m-%d %H:%M} UTC',
            None)
        row.state = 'SENT' if ok else 'FAILED'
        row.provider_message_id = message_id
        row.failure_reason = (error or '')[:500] or None
        row.sent_at = now() if ok else None
        sent += 1 if ok else 0
    db.session.commit()
    return sent


# --------------------------------------------------------------------------- weekly report
def build_weekly_report(customer_id, end=None):
    from .mobile_safety import MotionSafetySample
    end = end or now()
    start = end - timedelta(days=7)
    customer = db.session.get(Customer, customer_id)
    keys = ('HARSH_BRAKING', 'SEVERE_BRAKING', 'HARSH_ACCELERATION', 'POSSIBLE_ACCIDENT',
            'CRASH_DETECTED', 'ROLLOVER_DETECTED', 'EMERGENCY_ALERT')
    vehicles = []
    for asset in Asset.query.filter_by(customer_id=customer_id).order_by(Asset.name).all():
        rows = Location.query.filter(Location.customer_id == customer_id, Location.asset_id == asset.id,
                                     Location.sampled_at >= start, Location.sampled_at <= end) \
            .order_by(Location.sampled_at).limit(20000).all()
        if not rows:
            continue
        summary = fr.summarise_points([dict(t=r.sampled_at, lat=r.latitude, lon=r.longitude,
                                            speed=r.speed_kmh, acc=r.accuracy_m) for r in rows])
        events = Live360SafetyEvent.query.filter(Live360SafetyEvent.asset_id == asset.id,
                                                 Live360SafetyEvent.sampled_at >= start,
                                                 Live360SafetyEvent.sampled_at <= end,
                                                 Live360SafetyEvent.status != 'CANCELLED_BY_USER').all()
        counts = {k: sum(1 for e in events if e.event_type == k) for k in keys}
        motion = MotionSafetySample.query.filter(MotionSafetySample.asset_id == asset.id,
                                                 MotionSafetySample.sampled_at >= start).count()
        # Mirrors the tracking page: a score is only shown when there is enough motion data.
        score = fr.driving_score(counts) if motion >= 5 and len(rows) >= 10 else None
        vehicles.append(dict(name=asset.name, events=sum(counts.values()), score=score, **summary))
    name = customer.name if customer else f'customer {customer_id}'
    return fr.weekly_report_text(name, start, end, vehicles), vehicles


def send_weekly_report(customer_id):
    from .email_service import send_notification_email
    recipient = _recipient(customer_id)
    if not recipient:
        return False, 'no_contact_email'
    text, vehicles = build_weekly_report(customer_id)
    subject = f'Weekly fleet summary - {now():%Y-%m-%d}'
    row = EmailNotificationLog(customer_id=customer_id, recipient=recipient, subject=subject, severity='INFO', state='QUEUED')
    db.session.add(row)
    db.session.flush()
    ok, message_id, error = send_notification_email(recipient, None, subject, 'Weekly fleet summary', text, None)
    row.state = 'SENT' if ok else 'FAILED'
    row.provider_message_id = message_id
    row.failure_reason = (error or '')[:500] or None
    row.sent_at = now() if ok else None
    db.session.commit()
    return ok, error


def send_due_weekly_reports():
    """Monday 06:00 SAST onwards, once per week per customer that has e-mail notifications switched on."""
    from .models import FleetFeatureDefaults
    local = now().astimezone(SAST)
    if local.weekday() != 0 or local.hour < 6:
        return 0
    sent = 0
    since = now() - timedelta(days=6)
    for defaults in FleetFeatureDefaults.query.filter_by(email_notifications_enabled=True).all():
        already = EmailNotificationLog.query.filter(
            EmailNotificationLog.customer_id == defaults.customer_id,
            EmailNotificationLog.subject.like('Weekly fleet summary%'),
            EmailNotificationLog.state == 'SENT', EmailNotificationLog.created_at >= since).first()
        if already:
            continue
        ok, _ = send_weekly_report(defaults.customer_id)
        sent += 1 if ok else 0
    return sent


@gap_bp.route('/fleet/weekly-report', methods=['GET', 'POST'])
@login_required
def weekly_report():
    if request.method == 'POST':
        if current_user.role not in ADMIN_ROLES or not _csrf_ok():
            abort(403)
        ok, error = send_weekly_report(current_user.customer_id)
        flash('Weekly report sent.' if ok else f'Weekly report not sent: {error}', 'ok' if ok else 'error')
        return redirect(url_for('gap_closure.weekly_report'))
    text, vehicles = build_weekly_report(current_user.customer_id)
    return render_template('weekly_report.html', text=text, csrf=_csrf(), can_manage=current_user.role in ADMIN_ROLES)


# --------------------------------------------------------------------------- LoRaWAN webhook
def _webhook_token():
    header = request.headers.get('Authorization', '')
    if header.lower().startswith('bearer '):
        return header[7:].strip()
    return request.headers.get('X-Webhook-Token', '').strip()


@gap_bp.post('/api/v2/livestock/lorawan/uplink')
def lorawan_uplink():
    """ChirpStack v4 (HTTP integration, ?event=up) and The Things Stack v3 uplink webhooks.

    Auth: shared secret in env LORAWAN_WEBHOOK_TOKEN sent as 'Authorization: Bearer ...' or
    'X-Webhook-Token'. The tag DevEUI must already be registered as a livestock tag_uid and each
    LoRaWAN gateway EUI must be registered as a livestock gateway_uid. Unknown devices are ignored,
    never auto-created, so one tenant cannot create tags in another.
    """
    secret = os.getenv('LORAWAN_WEBHOOK_TOKEN', '').strip()
    if not secret:
        return jsonify(error='lorawan_webhook_not_configured'), 503
    if not hmac.compare_digest(_webhook_token().encode(), secret.encode()):
        return jsonify(error='unauthorized'), 401
    parsed, reason = lr.parse_lorawan_uplink(request.get_json(silent=True), request.args.get('event'))
    if not parsed:
        return (jsonify(status='ignored', reason=reason), 202) if reason == 'not_an_uplink_event' \
            else (jsonify(error=reason), 400)
    matches = LivestockAnimal.query.filter_by(tag_uid=parsed['dev_eui'], active=True).limit(2).all()
    if not matches:
        return jsonify(status='ignored', reason='unknown_tag'), 202
    if len(matches) > 1:  # same DevEUI registered by two accounts: refuse rather than guess the tenant
        return jsonify(status='ignored', reason='ambiguous_tag'), 202
    animal = matches[0]
    gateways = {lr.normalise_eui(g.gateway_uid): g for g in LivestockGateway.query.filter_by(
        customer_id=animal.customer_id, farm_id=animal.farm_id, active=True).all()}
    received, accepted, duplicates, unknown = now(), [], 0, []
    for obs in parsed['observations']:
        gateway = gateways.get(obs['gateway_eui'])
        if not gateway:
            unknown.append(obs['gateway_eui'])
            continue
        sequence = f"LW{parsed['f_cnt']}-{int(parsed['received_at'].timestamp())}" if parsed['received_at'] else f"LW{parsed['f_cnt']}"
        if LivestockTagReception.query.filter_by(gateway_id=gateway.id, tag_uid=animal.tag_uid, sequence=sequence).first():
            duplicates += 1
            continue
        if not -180 <= obs['rssi'] <= 0 or not -50 <= obs['snr'] <= 50:
            continue
        db.session.add(LivestockTagReception(
            customer_id=animal.customer_id, farm_id=animal.farm_id, gateway_id=gateway.id, animal_id=animal.id,
            tag_uid=animal.tag_uid, sequence=sequence, rssi=obs['rssi'], snr=obs['snr'],
            battery_pct=parsed['battery_pct'], movement_state=parsed['movement_state'], received_at=received))
        gateway.last_seen_at = received
        accepted.append((obs['rssi'], gateway))
    if not accepted:
        db.session.commit()
        return jsonify(status='ignored', reason='no_registered_gateway', unknown_gateways=unknown, duplicates=duplicates), 202
    best_rssi, best_gateway = max(accepted, key=lambda x: x[0])
    animal.gateway_id, animal.rssi, animal.last_seen_at = best_gateway.id, best_rssi, received
    animal.snr = next(o['snr'] for o in parsed['observations'] if lr.normalise_eui(best_gateway.gateway_uid) == o['gateway_eui'])
    if parsed['movement_state'] != 'UNKNOWN':
        animal.movement_state = parsed['movement_state']
    if parsed['battery_pct'] is not None:
        animal.battery_pct = parsed['battery_pct']
    db.session.flush()
    from .livestock_monitoring import evaluate_night_observation
    from .livestock_radio_location import estimate_animal
    farm = db.session.get(LivestockFarm, animal.farm_id)
    if farm:
        evaluate_night_observation(farm, animal, best_gateway, received)
    estimate_animal(animal, received)  # needs >= 3 calibrated gateways, otherwise stays INSUFFICIENT
    db.session.commit()
    return jsonify(status='accepted', tag=animal.tag_uid, receptions=len(accepted), duplicates=duplicates,
                   unknown_gateways=unknown, location_confidence=animal.location_confidence), 202


# --------------------------------------------------------------------------- flat-signal sweep
def sweep_flat_signal(current=None, window_hours=6.0, min_window_hours=4.0):
    """Raise a 'check this animal' alert for LoRa tags whose signal has stayed flat.

    The window starts no earlier than the farm's quiet-hours end, so normal overnight resting
    is never counted. Any tag-reported ACTIVE/MOVING sample inside the window cancels the flag.
    Thresholds are untuned defaults and need real farm data before being trusted.
    """
    from .livestock_monitoring import open_once, parse_hhmm
    current = current or now()
    local = current.astimezone(SAST)
    raised = 0
    for farm in LivestockFarm.query.all():
        quiet_end = parse_hhmm(farm.quiet_end, 300)
        quiet_start = parse_hhmm(farm.quiet_start, 1200)
        minute = local.hour * 60 + local.minute
        if minute < quiet_end or minute >= quiet_start:
            continue
        day_start = local.replace(hour=quiet_end // 60, minute=quiet_end % 60, second=0, microsecond=0)
        window_start = max(current - timedelta(hours=window_hours), day_start.astimezone(timezone.utc))
        if (current - window_start).total_seconds() < min_window_hours * 3600:
            continue
        recent = current - timedelta(minutes=30)
        for animal in LivestockAnimal.query.filter_by(farm_id=farm.id, active=True, tracker_type='LORA_EAR_TAG').all():
            if not animal.last_seen_at or aware(animal.last_seen_at) < recent:
                continue  # silent tags are handled by the roll call, not this check
            rows = LivestockTagReception.query.filter(LivestockTagReception.animal_id == animal.id,
                                                      LivestockTagReception.received_at >= window_start).all()
            if any(str(r.movement_state or '').upper() in ('ACTIVE', 'MOVING') for r in rows):
                continue
            verdict = lr.analyse_flat_signal([(r.gateway_id, aware(r.received_at), r.rssi) for r in rows],
                                             window_start, current, min_window_hours=min_window_hours)
            if verdict['flat']:
                open_once(farm, animal, None, 'POSSIBLE_NO_MOVEMENT', 'WARNING', 'Check this animal: signal unchanged',
                          f'{animal.display_name or animal.animal_uid}: received signal has stayed almost flat for about '
                          f'{verdict["detail"]["covered_hours"]} h during the day. This is a hint only. Check the animal.',
                          current, 720)
                raised += 1
    db.session.commit()
    return raised
