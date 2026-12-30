# AssetTrack 360 V16 - gap closure

Built on AT360_LIVESTOCK_V15_ROBUST_MULTIGATEWAY. What was changed, what was tested, what was NOT.

## Verification status
| Part | Status |
|---|---|
| Rule logic (engine-cut decision, distance/drift filter, driving score, report text, LoRaWAN uplink parsing, flat-signal analysis) | **Unit-tested: 23 tests pass** (`tests/test_gap_closure_rules.py`, no Flask needed) |
| Flask routes, database calls, templates, worker wiring, SOS button | **Compiled and syntax-checked only. NOT run.** Flask was not available where this was built. First real run is on your PC/Render. |
| Real e-mail delivery (Brevo), real ChirpStack/TTN webhook, real vehicle/relay, real animals | **Not tested** |

## Changes
1. **E-mail was broken** - the *Send Test Email* button imported `send_notification_email`, which did not exist, and only crash/rollover/SOS events were ever e-mailed. Added `send_notification_email` (email_service.py) and an alarm e-mail dispatcher: each new WARNING/CRITICAL alarm is e-mailed once (respects the existing per-asset e-mail switch and plan).
2. **SOS button** on the phone tracker page (`static/sos.js`): 5 s cancel window, last GPS position, retry if offline. Uses the existing `EMERGENCY_ALERT` path, which e-mails the account contact. It does not call emergency services.
3. **Engine-cut guard** (`gap_closure.engine_cut_guard`, wired into `create_output_command`): per vehicle choose DO1/DO2 as the engine-cut output on the new *Vehicle Safety* page. A cut needs: account admin, confirmation tick box, GPS fix < 120 s old, speed <= 5 km/h (configurable 0-10). Pulse blocked. Restore (OFF) always allowed. Every attempt audited.
4. **Weekly fleet report** (`/fleet/weekly-report` and Monday 06:00 SAST e-mail): distance (poor-accuracy fixes, GPS jumps and stationary drift excluded), max speed, event count, driving score ranking (score only where motion data exists).
5. **LoRaWAN webhook** `POST /api/v2/livestock/lorawan/uplink` for ChirpStack v4 (`?event=up`) and The Things Stack v3. Uses only RSSI/SNR + DevEUI, so it works with a tag whose payload format is unknown. Register tag DevEUI as the livestock *Tag UID* and gateway EUI as the *Gateway UID*. Unknown devices are ignored, never created.
6. **Flat-signal "Check this animal" alert**: signal almost unchanged for >= 4 h of daytime (window never includes the farm's quiet hours; any tag-reported movement cancels it). Hint only; thresholds are untuned.

## Corrections to what was said earlier
- Overspeed alarms **already existed** (Alert Settings: warning 100 / critical 120 km/h, plan "monitor" and above). Not rebuilt. They are single-sample, so one GPS spike can trigger them.
- The SIM808 board profile has **no digital inputs** (2 analog in, 2 digital out). Hardwired ignition/SOS inputs are therefore **not** built; they need either a firmware/board change or an analog-voltage workaround.

## Not done
- Push notifications (needs a web-push library + VAPID keys), two-factor sign-in, hardwired ignition/SOS input, per-vehicle recovery service.

## Set-up
- Render web service needs `BREVO_API_KEY`, `EMAIL_FROM_ADDRESS` (the worker already lists them) and `LORAWAN_WEBHOOK_TOKEN` (new, any long random string).
- Turn on *Email Notifications* in the app, and make sure a contact e-mail is saved.
- No database migration is required (no new tables or columns).

## First tests, in this order
1. `python -m pytest tests/test_gap_closure_rules.py` - must show 23 passed.
2. Start the app. Email Notifications > *Send Test Email*. Expect "Test email sent" (or a clear "email_provider_not_configured").
3. Phone tracker page: register, press *Send SOS alert*, press Cancel inside 5 s -> nothing sent. Press again and wait -> e-mail arrives.
4. Vehicle Safety page: set DO1 as engine cut. On the asset page, TURN ON DO1 without the tick -> blocked. With the tick while moving -> blocked. Stationary + tick -> queued. Check the audit trail.
5. Weekly Fleet Report page opens and lists vehicles with GPS points in the last 7 days.
6. Webhook: `curl -X POST "https://<host>/api/v2/livestock/lorawan/uplink?event=up" -H "Authorization: Bearer <token>" -H "Content-Type: application/json" -d @uplink.json` using a registered tag. Expect `status: accepted`.

---
## Update (V17): what changed in the verification status above
The V16 notes say the Flask routes were "NOT run". In V17 they **were** run (see `ACCOUNT_SECURITY_AND_PUSH_README.md`): `tests/test_v16_features_flow.py` exercises the engine-cut guard through the real `/output-command` route, Vehicle Safety page, weekly report (page, send, Monday schedule), alarm e-mail dispatcher, SOS event API, LoRaWAN webhook and flat-signal sweep on SQLite with e-mail faked. All pass. Real Brevo delivery, a real ChirpStack/TTN server, a real vehicle/relay and real animals are still untested.
