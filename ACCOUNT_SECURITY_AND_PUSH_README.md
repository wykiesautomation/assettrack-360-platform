# AssetTrack 360 V17 - two-factor sign-in and push notifications

Built on V16 (gap closure). Run `pip install -r requirements.txt pytest` then `python -m pytest tests` - expect **83 passed**.

## What was added
### Two-factor sign-in (2FA)
- After the password, users with 2FA enter a 6-digit code from Microsoft/Google Authenticator (TOTP, RFC 6238).
- **Security** page (top bar): set up with QR code + manual key, 8 one-time backup codes (shown once, stored only as keyed hashes), turn off (needs password + code), replace backup codes, forget trusted devices.
- "Remember this device for 30 days" (signed cookie, revoked by *Forget trusted devices*, turning 2FA off or an admin reset).
- Account policy (admins): **Require 2FA for everyone**. Users without it are held on the Security page until they enrol; they cannot turn it off. Default is optional. The admin must be enrolled first.
- Admin **Reset (lost phone)** for users of the same account. Emergency CLI: `python scripts/reset_2fa.py user@example.com`.
- Protections: codes cannot be replayed, 5 wrong codes/15 min lockout (shared with password-sensitive actions), pending sign-in expires after 5 min, CSRF on every form, secrets encrypted at rest (key = `AT360_2FA_KEY`, or `SECRET_KEY` if not set), audit-trail entries.
- No database migration: only new tables (`user_two_factor`, `customer_security_setting`, `push_subscription`, `push_delivery`).
- **There is no password-reset route in this build** (only an unused e-mail function), so there is no way around 2FA through it. If a reset route is added later it must also require the second factor.

### Push notifications (web push)
- Users press *Turn on for this device* on the Security page; browser asks permission; a service worker (`/sw.js`) shows the pop-up.
- Pushed (each item once): new WARNING/CRITICAL **alarms** (only where the existing *Push notifications* feature switch is on - Business plan and above), **confirmed safety events incl. SOS** (always), **livestock alerts** WARNING/CRITICAL (always). Critical items stay on screen until dismissed. E-mail remains the backup.
- Nothing is sent, and nothing is marked as sent, until the VAPID keys exist, so alerts are not lost.
- Expired devices (HTTP 404/410) are removed automatically; broken ones are disabled after repeated failures.

## Switching push on (one time)
1. `python scripts/generate_vapid_keys.py` - prints `VAPID_PRIVATE_KEY` and `VAPID_PUBLIC_KEY`.
2. In Render set `VAPID_PRIVATE_KEY`, `VAPID_PUBLIC_KEY`, `VAPID_SUBJECT` (a `mailto:` address) on **both** the web service and the worker (render.yaml already lists them).
3. Deploy (requirements now include `cryptography` and `pywebpush`).
4. Security page > *Turn on for this device* > *Send a test*.
5. Keep `SECRET_KEY` (or `AT360_2FA_KEY`) unchanged forever; changing it makes saved 2FA secrets unreadable and locks 2FA users out (use the reset tools).

## Verification status
| Part | Status |
|---|---|
| TOTP | Matches the six RFC 6238 test vectors and the `pyotp` library |
| Whole sign-in/2FA flow on the real app (SQLite) | 14 tests: enrol, wrong/replayed code, backup codes, lockout, expiry, remember/forget device, forged cookie, disable, forced policy, admin reset, cross-account reset refused, CSRF on every form |
| Push message format | A real `pywebpush` message was sent to a local fake push server and **decrypted with a browser-style key; the VAPID signature verified** |
| Push dispatch | Tested with a fake sender: once-only, plan gating, no keys = nothing marked sent, 404/410 cleanup |
| Real delivery by Google/Mozilla/Apple, pop-up on a phone, iPhone Home-Screen behaviour | **Not tested** - needs your first real device test |
| Authenticator app scanning the QR / real phone clock | **Not tested** (the QR is generated; the code maths is verified) |
| PostgreSQL on Render | **Not tested** (tests use SQLite; only new tables, no ALTERs) |

## Bugs found by the tests and fixed
- An **empty CSRF token matched an empty session token** (affected the new 2FA forms and the V16 Vehicle Safety / Weekly Report forms). Now an empty token never matches.
- The existing `test_sim800l_profile_repair_isolated.py` swapped a stub `app` package into the interpreter and broke every later test; it now restores the real one.

## First real checks, in order
1. `python -m pytest tests` -> 83 passed.
2. Security page -> set up 2FA with your phone -> save the backup codes -> sign out -> sign in with a code.
3. Sign in once with a backup code, and once with "Remember this device".
4. After the push keys: Security -> turn on -> test. On an iPhone add the site to the Home Screen first.
5. Create a test alarm and confirm one pop-up (not two) arrives.
