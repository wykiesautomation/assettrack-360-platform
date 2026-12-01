"""Pure fleet rules (standard library only, no Flask or database imports).

Kept dependency-free so the logic can be unit-tested without the web stack.
Used by app/gap_closure.py.
"""
import math
from datetime import datetime, timezone

ENGINE_CUT_MAX_SPEED_KMH = 5.0       # vehicle must be effectively stopped
ENGINE_CUT_MAX_FIX_AGE_S = 120       # GPS fix used for the speed check must be fresh
MAX_PLAUSIBLE_KMH = 250.0            # implied speed above this = GPS jump, ignore the step
MIN_ACCURACY_M = 50.0                # fixes worse than this are not used for distance
DRIFT_STEP_M = 15.0                  # stationary steps shorter than this are GPS drift


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# ---------------------------------------------------------------- engine cut
def engine_cut_decision(action, channel, cut_channel, role, confirmed, speed_kmh,
                        fix_age_s, max_speed_kmh=ENGINE_CUT_MAX_SPEED_KMH):
    """Decide whether an output command may proceed.

    Returns (allowed: bool, reason: str). Only the channel configured as the engine-cut
    channel is restricted. Switching the output OFF (restoring the engine) is always allowed.
    A pulse is never allowed on the engine-cut channel.
    """
    if not cut_channel or str(channel).upper() != str(cut_channel).upper():
        return True, 'not_engine_cut_channel'
    action = str(action).upper()
    if action == 'OUTPUT_OFF':
        return True, 'restore_always_allowed'
    if action != 'OUTPUT_ON':
        return False, 'Engine cut only supports ON (cut) and OFF (restore); pulse is blocked.'
    if role not in ('customer_admin', 'platform_admin'):
        return False, 'Only an account administrator can cut an engine.'
    if not confirmed:
        return False, 'Tick the confirmation box to cut the engine.'
    if speed_kmh is None or fix_age_s is None:
        return False, 'No recent GPS speed. Engine cut is blocked until a fresh GPS fix is received.'
    if fix_age_s > ENGINE_CUT_MAX_FIX_AGE_S:
        return False, f'Last GPS fix is {int(fix_age_s)} s old. A fix newer than {ENGINE_CUT_MAX_FIX_AGE_S} s is required.'
    if speed_kmh > max_speed_kmh:
        return False, f'Vehicle is moving at {speed_kmh:.0f} km/h. Engine cut is only allowed at {max_speed_kmh:.0f} km/h or less.'
    return True, 'stationary_and_confirmed'


# ------------------------------------------------------------ driving score
def driving_score(counts):
    """Same formula the tracking page already uses (kept identical on purpose)."""
    g = lambda k: int(counts.get(k, 0) or 0)
    return max(0, min(100, 100 - g('HARSH_BRAKING') * 3 - g('SEVERE_BRAKING') * 6
                      - g('HARSH_ACCELERATION') * 2 - g('POSSIBLE_ACCIDENT') * 15
                      - g('CRASH_DETECTED') * 25 - g('ROLLOVER_DETECTED') * 35
                      - g('EMERGENCY_ALERT') * 10))


# ----------------------------------------------------------- weekly summary
def _ts(value):
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(str(value).replace('Z', '+00:00'))


def summarise_points(points):
    """points: iterable of dicts with t, lat, lon, speed (km/h), acc (m).

    Returns distance_km, max_speed_kmh, moving_minutes and fix counts. Poor-accuracy fixes,
    implausible jumps and stationary drift are excluded, and the counts say how many were.
    """
    rows = sorted(points, key=lambda p: _ts(p['t']))
    good, rejected = [], 0
    for p in rows:
        acc = p.get('acc')
        if acc is not None and float(acc) > MIN_ACCURACY_M:
            rejected += 1
            continue
        good.append(p)
    dist = 0.0
    moving_s = 0.0
    max_speed = 0.0
    jumps = drift = 0
    for a, b in zip(good, good[1:]):
        dt = (_ts(b['t']) - _ts(a['t'])).total_seconds()
        if dt <= 0:
            continue
        step = haversine_m(a['lat'], a['lon'], b['lat'], b['lon'])
        if step / dt * 3.6 > MAX_PLAUSIBLE_KMH:
            jumps += 1
            continue
        sa, sb = float(a.get('speed') or 0), float(b.get('speed') or 0)
        if sa == 0 and sb == 0 and step < DRIFT_STEP_M:
            drift += 1
            continue
        dist += step
        if max(sa, sb) > 0 and dt <= 600:
            moving_s += dt
    for p in good:
        max_speed = max(max_speed, float(p.get('speed') or 0))
    return {'distance_km': round(dist / 1000.0, 1), 'max_speed_kmh': round(max_speed),
            'moving_minutes': round(moving_s / 60.0), 'fixes_used': len(good),
            'fixes_rejected_accuracy': rejected, 'jumps_ignored': jumps, 'drift_ignored': drift}


def rank_vehicles(rows):
    """rows: dicts with name, distance_km, score (None allowed). Best score first; unscored last."""
    return sorted(rows, key=lambda r: (r.get('score') is None, -(r.get('score') or 0), -(r.get('distance_km') or 0)))


def weekly_report_text(customer_name, period_start, period_end, vehicles):
    """Plain-text body. `vehicles` is already summarised; nothing is invented here."""
    lines = [f'Weekly fleet summary for {customer_name}',
             f'Period: {period_start:%Y-%m-%d} to {period_end:%Y-%m-%d}', '']
    if not vehicles:
        return '\n'.join(lines + ['No vehicles with location data in this period.'])
    total = sum(v.get('distance_km') or 0 for v in vehicles)
    lines.append(f'Vehicles reporting: {len(vehicles)}    Total distance: {total:.1f} km')
    lines.append('')
    lines.append(f'{"Vehicle":<26}{"km":>8}{"Max km/h":>10}{"Events":>8}{"Score":>7}')
    for v in rank_vehicles(vehicles):
        score = '-' if v.get('score') is None else str(v['score'])
        lines.append(f'{str(v["name"])[:25]:<26}{v.get("distance_km", 0):>8.1f}{v.get("max_speed_kmh", 0):>10}{v.get("events", 0):>8}{score:>7}')
    lines += ['', 'Score is shown only where the vehicle has motion-sensor data. "-" means not enough data.',
              'Distance excludes poor-accuracy GPS fixes, GPS jumps and stationary drift.']
    return '\n'.join(lines)
