"""Web-push sending and the worker dispatcher.

Needs env VAPID_PRIVATE_KEY and VAPID_PUBLIC_KEY (create with scripts/generate_vapid_keys.py) and
the `pywebpush` package. Without them nothing is sent and nothing is marked as delivered, so
alerts are not lost when keys are added later.
"""
import os
from datetime import datetime, timedelta, timezone

from flask import current_app

from . import db
from . import security_rules as sr
from .security_models import PushDelivery, PushSubscription


def now():
    return datetime.now(timezone.utc)


def vapid_ready():
    return bool(os.getenv('VAPID_PRIVATE_KEY', '').strip() and os.getenv('VAPID_PUBLIC_KEY', '').strip())


def _subject():
    explicit = os.getenv('VAPID_SUBJECT', '').strip()
    if explicit:
        return explicit
    sender = os.getenv('EMAIL_FROM_ADDRESS', '').strip()
    return f'mailto:{sender}' if sender else 'mailto:admin@example.com'


def send_one(subscription, payload, urgent=False):
    """Send one push. Returns the HTTP status from the push service, or None on a network or setup error."""
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        current_app.logger.error('pywebpush is not installed; web push disabled')
        return None
    try:
        response = webpush(
            subscription_info={'endpoint': subscription.endpoint,
                               'keys': {'p256dh': subscription.p256dh, 'auth': subscription.auth}},
            data=payload, vapid_private_key=os.getenv('VAPID_PRIVATE_KEY', '').strip(),
            vapid_claims={'sub': _subject()}, ttl=3600 if urgent else 900,
            headers={'Urgency': 'high' if urgent else 'normal'}, timeout=10)
        return int(getattr(response, 'status_code', 201))
    except WebPushException as error:
        response = getattr(error, 'response', None)
        status = getattr(response, 'status_code', None)
        current_app.logger.warning('Web push rejected status=%s', status)
        return status
    except Exception as error:  # network problem, bad key, etc.
        current_app.logger.warning('Web push failed: %s', type(error).__name__)
        return None


def push_to_subscriptions(subs, payload, urgent=False, sender=None):
    """Send to each subscription and keep the table tidy. Returns the number delivered."""
    sender = sender or send_one
    delivered = 0
    for sub in subs:
        status = sender(sub, payload, urgent)
        action = sr.push_status_action(status)
        if action == 'ok':
            sub.last_success_at, sub.fail_count = now(), 0
            delivered += 1
        elif action == 'delete':
            db.session.delete(sub)
        else:
            sub.fail_count = (sub.fail_count or 0) + (3 if action == 'disable' else 1)
            if sub.fail_count >= 10:
                sub.active = False
    db.session.commit()
    return delivered


def push_to_customer(customer_id, payload, urgent=False, sender=None):
    subs = PushSubscription.query.filter_by(customer_id=customer_id, active=True).all()
    return push_to_subscriptions(subs, payload, urgent, sender)


def _already(kind, ref_id):
    return PushDelivery.query.filter_by(kind=kind, ref_id=ref_id).first() is not None


def _record(customer_id, kind, ref_id, count):
    db.session.add(PushDelivery(customer_id=customer_id, kind=kind, ref_id=ref_id, sent_count=count))
    db.session.commit()


def dispatch_pushes(sender=None, limit=30):
    """Push new alarms, confirmed safety events (including SOS) and livestock alerts. Each is pushed once."""
    if not vapid_ready():
        return 0
    from .models import Alarm, Asset, Live360SafetyEvent, LivestockAlert
    from .security_privacy import effective_features
    cutoff = now() - timedelta(hours=24)
    total = 0

    for alarm in Alarm.query.filter(Alarm.state == 'OPEN', Alarm.severity.in_(('WARNING', 'CRITICAL')),
                                    Alarm.opened_at >= cutoff).order_by(Alarm.opened_at).limit(limit).all():
        if _already('ALARM', alarm.id):
            continue
        asset = db.session.get(Asset, alarm.asset_id)
        if not asset or not effective_features(asset).get('push_notifications'):
            continue
        payload = sr.build_push_payload(f'{alarm.severity}: {asset.name}', alarm.message, '/alarms',
                                        alarm.severity, f'alarm-{alarm.id}')
        count = push_to_customer(alarm.customer_id, payload, alarm.severity == 'CRITICAL', sender)
        _record(alarm.customer_id, 'ALARM', alarm.id, count)
        total += count

    for event in Live360SafetyEvent.query.filter(Live360SafetyEvent.status == 'CONFIRMED',
                                                 Live360SafetyEvent.sampled_at >= cutoff) \
            .order_by(Live360SafetyEvent.sampled_at).limit(limit).all():
        if _already('SAFETY', event.id):
            continue
        asset = db.session.get(Asset, event.asset_id)
        name = event.event_type.replace('_', ' ').title()
        kind_sos = event.event_type == 'EMERGENCY_ALERT'
        payload = sr.build_push_payload(('SOS: ' if kind_sos else 'CRITICAL: ') + (asset.name if asset else 'vehicle'),
                                        'SOS alert received. Open the app for the position.' if kind_sos else f'{name} detected.',
                                        f'/asset/{event.asset_id}', 'CRITICAL', f'safety-{event.id}')
        count = push_to_customer(event.customer_id, payload, True, sender)
        _record(event.customer_id, 'SAFETY', event.id, count)
        total += count

    for alert in LivestockAlert.query.filter(LivestockAlert.state == 'OPEN', LivestockAlert.severity.in_(('WARNING', 'CRITICAL')),
                                             LivestockAlert.opened_at >= cutoff).order_by(LivestockAlert.opened_at).limit(limit).all():
        if _already('LIVESTOCK', alert.id):
            continue
        payload = sr.build_push_payload(alert.title, alert.detail, '/livestock', alert.severity, f'livestock-{alert.id}')
        count = push_to_customer(alert.customer_id, payload, alert.severity == 'CRITICAL', sender)
        _record(alert.customer_id, 'LIVESTOCK', alert.id, count)
        total += count
    return total
