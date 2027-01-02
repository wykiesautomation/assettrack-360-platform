"""Shared fixtures for the tests that need the real Flask app (SQLite, no network)."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:  # SQLite cannot auto-increment BIGINT primary keys (PostgreSQL can); make tests behave like production
    from sqlalchemy import BigInteger
    from sqlalchemy.ext.compiler import compiles

    @compiles(BigInteger, 'sqlite')
    def _bigint_as_integer(type_, compiler, **kw):
        return 'INTEGER'
except ImportError:
    pass

KEEP_TABLES = {'subscription_plan'}      # seeded once by create_app


@pytest.fixture(scope='session')
def _app_once():
    pytest.importorskip('flask')
    folder = tempfile.mkdtemp(prefix='at360-test-')
    os.environ['DATABASE_URL'] = f'sqlite:///{folder}/t.db'
    os.environ['SECRET_KEY'] = 'test-secret-key-for-unit-tests'
    from app import create_app
    return create_app({'TESTING': True})


@pytest.fixture()
def app(_app_once, monkeypatch):
    for name in ('BREVO_API_KEY', 'EMAIL_FROM_ADDRESS', 'VAPID_PRIVATE_KEY', 'VAPID_PUBLIC_KEY', 'LORAWAN_WEBHOOK_TOKEN', 'AT360_2FA_KEY'):
        monkeypatch.delenv(name, raising=False)
    from app import db
    with _app_once.app_context():          # start every test from empty tables
        db.session.remove()
        for table in reversed(db.metadata.sorted_tables):
            if table.name not in KEEP_TABLES:
                db.session.execute(table.delete())
        db.session.commit()
    yield _app_once


def make_user(app, email='boss@example.com', role='customer_admin', password='CorrectHorse!42', customer_id=None, plan='business'):
    """Create a customer (or reuse one) with a verified user, workspace profile, site, asset and plan."""
    from werkzeug.security import generate_password_hash
    from app import db
    from app.models import Asset, Customer, Site, Subscription, SubscriptionPlan, User, WorkspaceProfile
    with app.app_context():
        if customer_id is None:
            customer = Customer(name='Acme Farms', slug=f'acme-{email}')
            db.session.add(customer); db.session.flush()
            customer_id = customer.id
            db.session.add(WorkspaceProfile(customer_id=customer_id, contact_email=email))
            site = Site(customer_id=customer_id, name='Main'); db.session.add(site); db.session.flush()
            db.session.add(Asset(customer_id=customer_id, site_id=site.id, name='Truck 1', asset_type='MOBILE_TRACKER'))
            db.session.add(Subscription(customer_id=customer_id, plan_id=SubscriptionPlan.query.filter_by(code=plan).first().id, state='ACTIVE', access_source='PAID'))
        user = User(customer_id=customer_id, email=email, name=email.split('@')[0].title(), role=role,
                    password_hash=generate_password_hash(password), email_verified=True)
        db.session.add(user); db.session.commit()
        return customer_id, user.id
