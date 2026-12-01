#!/usr/bin/env python3
"""Emergency: remove two-factor sign-in for one user, e.g. the only admin lost phone and backup codes.
Usage:  python scripts/reset_2fa.py user@example.com
Run it where DATABASE_URL points at the production database."""
import sys
sys.path.insert(0, '.')
from app import create_app, db
from app.models import User
from app.security_models import UserTwoFactor

if len(sys.argv) != 2:
    raise SystemExit(__doc__)
app = create_app()
with app.app_context():
    user = User.query.filter_by(email=sys.argv[1].strip().lower()).first()
    if not user:
        raise SystemExit('No such user')
    removed = UserTwoFactor.query.filter_by(user_id=user.id).delete()
    db.session.commit()
    print(f'Two-factor removed for {user.email} ({removed} record).')
