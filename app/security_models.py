"""New tables for two-factor sign-in and web push. Only new tables are added, so no ALTER TABLE
migration is needed; db.create_all() creates them."""
from datetime import datetime, timezone
from . import db


def now():
    return datetime.now(timezone.utc)


class UserTwoFactor(db.Model):
    __tablename__ = 'user_two_factor'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, unique=True, index=True)
    secret_enc = db.Column(db.Text, nullable=False)
    enabled = db.Column(db.Boolean, default=False, nullable=False)
    last_step = db.Column(db.BigInteger, default=0, nullable=False)
    trust_nonce = db.Column(db.String(40), nullable=False)
    backup_hashes = db.Column(db.JSON, default=list, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=now, nullable=False)
    enabled_at = db.Column(db.DateTime(timezone=True))


class CustomerSecuritySetting(db.Model):
    __tablename__ = 'customer_security_setting'
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=False, unique=True, index=True)
    require_2fa = db.Column(db.Boolean, default=False, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=now, onupdate=now, nullable=False)


class PushSubscription(db.Model):
    __tablename__ = 'push_subscription'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=False, index=True)
    endpoint = db.Column(db.String(600), nullable=False, unique=True)
    p256dh = db.Column(db.String(120), nullable=False)
    auth = db.Column(db.String(40), nullable=False)
    user_agent = db.Column(db.String(200))
    active = db.Column(db.Boolean, default=True, nullable=False, index=True)
    fail_count = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=now, nullable=False)
    last_success_at = db.Column(db.DateTime(timezone=True))


class PushDelivery(db.Model):
    """One row per thing already pushed, so nothing is pushed twice."""
    __tablename__ = 'push_delivery'
    __table_args__ = (db.UniqueConstraint('kind', 'ref_id', name='uq_push_delivery_kind_ref'),)
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)
    ref_id = db.Column(db.Integer, nullable=False)
    sent_count = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=now, nullable=False, index=True)
