"""Two-factor sign-in (TOTP + backup codes), account 2FA policy and web-push subscription routes."""
import io
import os
import secrets
import time
from datetime import datetime, timezone

from flask import (Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)
from flask_login import current_user, login_required, login_user
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash

from . import db
from . import push_service
from . import security_rules as sr
from .models import RegistrationAttempt, SecurityAuditEvent, User
from .security_models import CustomerSecuritySetting, PushSubscription, UserTwoFactor

sec_bp = Blueprint('account_security', __name__)
ADMIN_ROLES = ('customer_admin', 'platform_admin')
PENDING_SECONDS = 300
TRUST_DAYS = 30
TRUST_COOKIE = 'at360_td'
# Paths that must stay reachable while an account is forced to enrol.
GATE_EXEMPT = ('/static/', '/api/', '/security', '/logout', '/sw.js', '/push/', '/health', '/login')


def now():
    return datetime.now(timezone.utc)


def _key_material():
    return os.getenv('AT360_2FA_KEY', '').strip() or current_app.config['SECRET_KEY']


def _csrf():
    if 'sec_csrf' not in session:
        session['sec_csrf'] = secrets.token_urlsafe(32)
    return session['sec_csrf']


def _csrf_ok():
    sent = str(request.form.get('csrf') or request.headers.get('X-CSRF-Token') or '')
    expected = str(session.get('sec_csrf') or '')
    return bool(sent and expected) and secrets.compare_digest(sent, expected)   # an empty token must never match


def _audit(user, event, summary):
    db.session.add(SecurityAuditEvent(customer_id=user.customer_id, event_type=event, actor_type='USER',
                                      actor_id=getattr(current_user, 'id', None) if current_user.is_authenticated else user.id,
                                      safe_summary=summary[:500], source_ip=request.remote_addr))


def _row(user, enabled=None):
    query = UserTwoFactor.query.filter_by(user_id=user.id)
    if enabled is not None:
        query = query.filter_by(enabled=enabled)
    return query.first()


def requires_2fa(customer_id):
    item = CustomerSecuritySetting.query.filter_by(customer_id=customer_id).first()
    return bool(item and item.require_2fa)


def _serializer():
    return URLSafeTimedSerializer(current_app.config['SECRET_KEY'], salt='at360-trusted-device-v1')


def _trusted_device(user, row):
    cookie = request.cookies.get(TRUST_COOKIE)
    if not cookie:
        return False
    try:
        data = _serializer().loads(cookie, max_age=TRUST_DAYS * 86400)
    except (BadSignature, SignatureExpired):
        return False
    return data.get('u') == user.id and secrets.compare_digest(str(data.get('n', '')), row.trust_nonce)


def _attempt_counts(email):
    from .routes import _attempt_count
    return _attempt_count(email, '2FA', 15, False), _attempt_count(email, '2FA', 15, True)


def _record(email, ok):
    from .routes import _record_attempt
    _record_attempt(email, '2FA', ok)


def _clear_failures(email):
    from .routes import _client_ip, _privacy_hash
    RegistrationAttempt.query.filter(RegistrationAttempt.action == '2FA', RegistrationAttempt.accepted.is_(False),
                                     RegistrationAttempt.email_hash == _privacy_hash(email)).delete(synchronize_session=False)


def check_code(user, row, code, backup=False):
    """Verify a TOTP or backup code and update the row. Returns True or False. Caller commits."""
    if backup:
        ok, remaining = sr.use_backup_code(code, row.backup_hashes or [], _key_material())
        if ok:
            row.backup_hashes = remaining
        return ok
    secret = sr.decrypt_secret(row.secret_enc, _key_material())
    if not secret:
        current_app.logger.error('2FA secret for user %s cannot be decrypted (key changed?)', user.id)
        return False
    step = sr.verify_totp(secret, code, last_step=row.last_step)
    if step is None:
        return False
    row.last_step = step
    return True


# ---------------------------------------------------------------- sign-in step
def second_factor_redirect(user):
    """Called by the password login. Returns a redirect to the code page, or None if no code is needed."""
    row = _row(user, enabled=True)
    if not row or _trusted_device(user, row):
        return None
    session.clear()
    session['2fa_uid'] = user.id
    session['2fa_ts'] = time.time()
    return redirect(url_for('account_security.login_2fa'))


@sec_bp.route('/login/2fa', methods=['GET', 'POST'])
def login_2fa():
    uid, started = session.get('2fa_uid'), session.get('2fa_ts', 0)
    if not uid or time.time() - float(started) > PENDING_SECONDS:
        session.pop('2fa_uid', None)
        flash('Sign-in expired. Enter your password again.', 'error')
        return redirect(url_for('main.login'))
    user = db.session.get(User, uid)
    row = _row(user, enabled=True) if user else None
    if not user or not user.active or not row:
        session.pop('2fa_uid', None)
        return redirect(url_for('main.login'))
    backup = request.values.get('mode') == 'backup'
    if request.method == 'POST':
        if not _csrf_ok():
            abort(403)
        by_email, by_ip = _attempt_counts(user.email)
        if by_email >= 5 or by_ip >= 15:
            flash('Too many incorrect codes. Please wait 15 minutes.', 'error')
            return render_template('login_2fa.html', backup=backup, csrf=_csrf())
        ok = check_code(user, row, request.form.get('code', ''), backup)
        _record(user.email, ok)
        db.session.commit()
        if ok:
            _clear_failures(user.email)
            if backup:
                _audit(user, '2FA_BACKUP_CODE_USED', f'{len(row.backup_hashes or [])} backup codes left')
            remember = request.form.get('remember') == 'yes'
            nonce = row.trust_nonce
            db.session.commit()
            session.clear()
            login_user(user, fresh=True)
            target = redirect(url_for('admin.dashboard') if user.role == 'platform_admin' else url_for('main.dashboard'))
            if remember:
                target.set_cookie(TRUST_COOKIE, _serializer().dumps({'u': user.id, 'n': nonce}),
                                  max_age=TRUST_DAYS * 86400, httponly=True, samesite='Lax',
                                  secure=bool(current_app.config.get('SESSION_COOKIE_SECURE')))
            if backup and len(row.backup_hashes or []) <= 2:
                flash('You are almost out of backup codes. Create new ones under Security.', 'error')
            return target
        flash('That code is not correct.', 'error')
    return render_template('login_2fa.html', backup=backup, csrf=_csrf())


@sec_bp.before_app_request
def enforce_required_2fa():
    if not current_user.is_authenticated or request.path.startswith(GATE_EXEMPT):
        return None
    if current_user.role == 'platform_admin' or not requires_2fa(current_user.customer_id):
        return None
    if _row(current_user, enabled=True):
        return None
    flash('Your account requires two-factor sign-in. Set it up to continue.', 'error')
    return redirect(url_for('account_security.security'))


# ------------------------------------------------------------------ security page
def _qr_svg(uri):
    try:
        import segno
        out = io.BytesIO()
        segno.make(uri, error='m').save(out, kind='svg', scale=5, border=2, dark='#000000', light='#ffffff', xmldecl=False)
        return out.getvalue().decode('utf-8')
    except Exception:
        current_app.logger.warning('QR code could not be generated; showing the key only')
        return None


def _page(**extra):
    enabled = _row(current_user, enabled=True)
    pending = _row(current_user, enabled=False)
    context = dict(csrf=_csrf(), enabled=bool(enabled), pending=bool(pending), codes_left=len(enabled.backup_hashes or []) if enabled else 0,
                   required=requires_2fa(current_user.customer_id), can_manage=current_user.role in ADMIN_ROLES,
                   push_ready=push_service.vapid_ready(), push_devices=PushSubscription.query.filter_by(user_id=current_user.id, active=True).count(),
                   qr_svg=None, secret_text=None, new_codes=None, users=[])
    if pending:
        secret = sr.decrypt_secret(pending.secret_enc, _key_material())
        if secret:
            context['secret_text'] = sr.format_secret(secret)
            context['qr_svg'] = _qr_svg(sr.otpauth_uri(secret, current_user.email))
    if context['can_manage']:
        for user in User.query.filter_by(customer_id=current_user.customer_id, active=True).order_by(User.name).all():
            context['users'].append(dict(id=user.id, name=user.name, email=user.email, role=user.role,
                                         enrolled=bool(_row(user, enabled=True)), me=user.id == current_user.id))
    context.update(extra)
    return render_template('security.html', **context)


@sec_bp.get('/security')
@login_required
def security():
    return _page()


def _needs_password_and_code(row):
    """Both the account password and a current code are required for sensitive changes.

    Failures share the sign-in lockout counter, so a stolen session cannot guess codes freely.
    Returns an error message or None. The caller must commit (the attempt row is added here).
    """
    by_email, by_ip = _attempt_counts(current_user.email)
    if by_email >= 5 or by_ip >= 15:
        return 'Too many incorrect attempts. Please wait 15 minutes.'
    if not check_password_hash(current_user.password_hash, request.form.get('password', '')):
        _record(current_user.email, False)
        return 'Password is not correct.'
    if not check_code(current_user, row, request.form.get('code', ''), request.form.get('mode') == 'backup'):
        _record(current_user.email, False)
        return 'The code is not correct.'
    return None


@sec_bp.post('/security/2fa/start')
@login_required
def start_2fa():
    if not _csrf_ok():
        abort(403)
    if _row(current_user, enabled=True):
        flash('Two-factor sign-in is already on.', 'ok')
        return redirect(url_for('account_security.security'))
    UserTwoFactor.query.filter_by(user_id=current_user.id, enabled=False).delete()
    db.session.add(UserTwoFactor(user_id=current_user.id, secret_enc=sr.encrypt_secret(sr.new_secret(), _key_material()),
                                 trust_nonce=secrets.token_hex(16), backup_hashes=[]))
    db.session.commit()
    return redirect(url_for('account_security.security'))


@sec_bp.post('/security/2fa/confirm')
@login_required
def confirm_2fa():
    if not _csrf_ok():
        abort(403)
    row = _row(current_user, enabled=False)
    if not row:
        return redirect(url_for('account_security.security'))
    if not check_code(current_user, row, request.form.get('code', '')):
        flash('That code is not correct. Check the phone clock and try the next code.', 'error')
        return redirect(url_for('account_security.security'))
    plain, hashes = sr.new_backup_codes(_key_material())
    row.enabled, row.enabled_at, row.backup_hashes, row.trust_nonce = True, now(), hashes, secrets.token_hex(16)
    _audit(current_user, '2FA_ENABLED', 'Two-factor sign-in enabled')
    db.session.commit()
    flash('Two-factor sign-in is now on.', 'ok')
    return _page(new_codes=plain)


@sec_bp.post('/security/2fa/disable')
@login_required
def disable_2fa():
    if not _csrf_ok():
        abort(403)
    row = _row(current_user, enabled=True)
    if not row:
        return redirect(url_for('account_security.security'))
    if requires_2fa(current_user.customer_id) and current_user.role != 'platform_admin':
        flash('Your account requires two-factor sign-in, so it cannot be turned off.', 'error')
        return redirect(url_for('account_security.security'))
    problem = _needs_password_and_code(row)
    if problem:
        db.session.commit()
        flash(problem, 'error')
        return redirect(url_for('account_security.security'))
    db.session.delete(row)
    _audit(current_user, '2FA_DISABLED', 'Two-factor sign-in disabled by the user')
    db.session.commit()
    flash('Two-factor sign-in is now off.', 'ok')
    return redirect(url_for('account_security.security'))


@sec_bp.post('/security/2fa/backup-codes')
@login_required
def new_codes():
    if not _csrf_ok():
        abort(403)
    row = _row(current_user, enabled=True)
    if not row:
        return redirect(url_for('account_security.security'))
    problem = _needs_password_and_code(row)
    if problem:
        db.session.commit()
        flash(problem, 'error')
        return redirect(url_for('account_security.security'))
    plain, hashes = sr.new_backup_codes(_key_material())
    row.backup_hashes = hashes
    _audit(current_user, '2FA_BACKUP_CODES_RENEWED', 'Backup codes replaced')
    db.session.commit()
    return _page(new_codes=plain)


@sec_bp.post('/security/2fa/forget-devices')
@login_required
def forget_devices():
    if not _csrf_ok():
        abort(403)
    row = _row(current_user, enabled=True)
    if row:
        row.trust_nonce = secrets.token_hex(16)
        _audit(current_user, '2FA_TRUSTED_DEVICES_CLEARED', 'All trusted devices must enter a code again')
        db.session.commit()
    flash('All devices will ask for a code at next sign-in.', 'ok')
    return redirect(url_for('account_security.security'))


@sec_bp.post('/security/2fa/require')
@login_required
def require_2fa():
    if not _csrf_ok() or current_user.role not in ADMIN_ROLES:
        abort(403)
    want = request.form.get('require') == 'on'
    if want and not _row(current_user, enabled=True):
        flash('Turn on two-factor sign-in for yourself first.', 'error')
        return redirect(url_for('account_security.security'))
    item = CustomerSecuritySetting.query.filter_by(customer_id=current_user.customer_id).first()
    if not item:
        item = CustomerSecuritySetting(customer_id=current_user.customer_id)
        db.session.add(item)
    item.require_2fa = want
    _audit(current_user, '2FA_POLICY_CHANGED', f'require_2fa={want}')
    db.session.commit()
    flash('Everyone on this account must now use two-factor sign-in.' if want else 'Two-factor sign-in is optional again.', 'ok')
    return redirect(url_for('account_security.security'))


@sec_bp.post('/security/2fa/reset-user/<int:user_id>')
@login_required
def reset_user_2fa(user_id):
    """For a user who lost their phone and backup codes."""
    if not _csrf_ok() or current_user.role not in ADMIN_ROLES:
        abort(403)
    target = User.query.filter_by(id=user_id, customer_id=current_user.customer_id).first_or_404()
    if target.id == current_user.id:
        flash('Use "Turn off" for your own account.', 'error')
        return redirect(url_for('account_security.security'))
    UserTwoFactor.query.filter_by(user_id=target.id).delete()
    _audit(target, '2FA_RESET_BY_ADMIN', f'Reset for user {target.id} by admin {current_user.id}')
    db.session.commit()
    flash(f'Two-factor sign-in was reset for {target.name}. They set it up again at next sign-in.', 'ok')
    return redirect(url_for('account_security.security'))


# ------------------------------------------------------------------ web push
@sec_bp.get('/sw.js')
def service_worker():
    response = send_from_directory(os.path.join(current_app.root_path, 'static'), 'sw.js', mimetype='application/javascript')
    response.headers['Service-Worker-Allowed'] = '/'
    response.headers['Cache-Control'] = 'no-cache'
    return response


@sec_bp.get('/push/key')
@login_required
def push_key():
    ready = push_service.vapid_ready()
    return jsonify(configured=ready, key=os.getenv('VAPID_PUBLIC_KEY', '').strip() if ready else None)


@sec_bp.post('/push/subscribe')
@login_required
def push_subscribe():
    if not _csrf_ok():
        return jsonify(error='csrf'), 403
    if not push_service.vapid_ready():
        return jsonify(error='push_not_configured'), 503
    clean, reason = sr.valid_push_subscription(request.get_json(silent=True))
    if not clean:
        return jsonify(error=reason), 400
    sub = PushSubscription.query.filter_by(endpoint=clean['endpoint']).first()
    if not sub:
        if PushSubscription.query.filter_by(user_id=current_user.id, active=True).count() >= 10:
            return jsonify(error='too_many_devices'), 400
        sub = PushSubscription(endpoint=clean['endpoint'], p256dh=clean['p256dh'], auth=clean['auth'],
                               user_id=current_user.id, customer_id=current_user.customer_id)
        db.session.add(sub)
    sub.user_id, sub.customer_id, sub.p256dh, sub.auth = current_user.id, current_user.customer_id, clean['p256dh'], clean['auth']
    sub.active, sub.fail_count = True, 0
    sub.user_agent = (request.headers.get('User-Agent') or '')[:200]
    db.session.commit()
    return jsonify(status='subscribed')


@sec_bp.post('/push/unsubscribe')
@login_required
def push_unsubscribe():
    if not _csrf_ok():
        return jsonify(error='csrf'), 403
    endpoint = str((request.get_json(silent=True) or {}).get('endpoint') or '')
    sub = PushSubscription.query.filter_by(endpoint=endpoint, user_id=current_user.id).first()
    if sub:
        db.session.delete(sub)
        db.session.commit()
    return jsonify(status='unsubscribed')


@sec_bp.post('/push/test')
@login_required
def push_test():
    if not _csrf_ok():
        return jsonify(error='csrf'), 403
    if not push_service.vapid_ready():
        return jsonify(error='push_not_configured'), 503
    subs = PushSubscription.query.filter_by(user_id=current_user.id, active=True).all()
    if not subs:
        return jsonify(error='no_devices_registered'), 404
    payload = sr.build_push_payload('AssetTrack 360 test', 'Push notifications are working on this device.', '/security', 'INFO', 'test')
    return jsonify(status='sent', delivered=push_service.push_to_subscriptions(subs, payload), devices=len(subs))
