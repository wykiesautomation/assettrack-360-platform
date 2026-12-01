"""Pure livestock rules (standard library only).

1. parse_lorawan_uplink(): turns a ChirpStack v4 or The Things Stack v3 uplink webhook into
   per-gateway radio observations. Only RSSI/SNR and identity are required, so it works with a
   tag whose payload format is not known.
2. analyse_flat_signal(): flags a tag whose received signal has stayed almost flat for hours.
   This is a "check this animal" hint, never a claim that the animal is dead.
"""
import re
import statistics
from datetime import datetime, timezone


def normalise_eui(value):
    return re.sub(r'[^0-9A-F]', '', str(value or '').upper())[:16]


def _num(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_lorawan_uplink(payload, query_event=None):
    """Returns (parsed_dict | None, reason). Never raises on malformed input."""
    if not isinstance(payload, dict):
        return None, 'payload_not_object'
    # --- ChirpStack v4 (HTTP integration, JSON). The event type arrives in ?event=up.
    if 'deviceInfo' in payload or 'rxInfo' in payload:
        if query_event and query_event != 'up':
            return None, 'not_an_uplink_event'
        dev = normalise_eui((payload.get('deviceInfo') or {}).get('devEui'))
        obs = []
        for rx in payload.get('rxInfo') or []:
            gw, rssi = normalise_eui(rx.get('gatewayId')), _num(rx.get('rssi'))
            if gw and rssi is not None:
                obs.append({'gateway_eui': gw, 'rssi': int(round(rssi)), 'snr': _num(rx.get('snr'), 0.0)})
        decoded = payload.get('object') if isinstance(payload.get('object'), dict) else {}
        fcnt = payload.get('fCnt', 0)  # protobuf JSON omits zero values
        stamp, kind = payload.get('time'), 'chirpstack'
    # --- The Things Stack v3 webhook
    elif 'end_device_ids' in payload or 'uplink_message' in payload:
        up = payload.get('uplink_message')
        if not isinstance(up, dict):
            return None, 'not_an_uplink_event'
        dev = normalise_eui((payload.get('end_device_ids') or {}).get('dev_eui'))
        obs = []
        for rx in up.get('rx_metadata') or []:
            gw = normalise_eui((rx.get('gateway_ids') or {}).get('eui'))
            rssi = _num(rx.get('rssi'))
            if rssi is None:
                rssi = _num(rx.get('channel_rssi'))
            if gw and rssi is not None:
                obs.append({'gateway_eui': gw, 'rssi': int(round(rssi)), 'snr': _num(rx.get('snr'), 0.0)})
        decoded = up.get('decoded_payload') if isinstance(up.get('decoded_payload'), dict) else {}
        fcnt = up.get('f_cnt', 0)
        stamp, kind = payload.get('received_at'), 'ttn'
    else:
        return None, 'unrecognised_format'
    if len(dev) != 16:
        return None, 'dev_eui_missing_or_invalid'
    if not obs:
        return None, 'no_gateway_observations'
    battery = None
    for key in ('battery_pct', 'battery_percent', 'batteryLevel', 'battery'):
        value = _num(decoded.get(key))
        if value is not None and 0 <= value <= 100:
            battery = int(round(value))
            break
    movement = str(decoded.get('movement_state', '')).upper()
    if movement not in ('ACTIVE', 'RESTING', 'STILL', 'MOVING'):
        movement = 'UNKNOWN'
    try:
        received = datetime.fromisoformat(str(stamp).replace('Z', '+00:00'))
        received = received if received.tzinfo else received.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        received = None
    return {'kind': kind, 'dev_eui': dev, 'f_cnt': int(_num(fcnt, 0) or 0), 'observations': obs,
            'battery_pct': battery, 'movement_state': movement, 'received_at': received}, 'ok'


def analyse_flat_signal(samples, window_start, now, min_window_hours=4.0, min_samples=6,
                        max_spread_db=3.0, min_gateways=1):
    """samples: iterable of (gateway_id, datetime, rssi). Only samples at or after window_start count.

    A tag is "flat" when, for every gateway with enough samples, the RSSI spread (max - min) is
    within max_spread_db AND the samples cover at least min_window_hours. The window must be
    chosen by the caller to exclude normal overnight resting.
    Returns dict(flat: bool, reason: str, detail: dict).
    """
    per_gw = {}
    for gw, t, rssi in samples:
        if t >= window_start and rssi is not None:
            per_gw.setdefault(gw, []).append((t, float(rssi)))
    usable = {gw: v for gw, v in per_gw.items() if len(v) >= min_samples}
    if len(usable) < min_gateways:
        return {'flat': False, 'reason': 'not_enough_samples', 'detail': {'gateways_with_data': len(per_gw)}}
    first = min(t for v in usable.values() for t, _ in v)
    covered_h = (now - first).total_seconds() / 3600.0
    if covered_h < min_window_hours:
        return {'flat': False, 'reason': 'window_too_short', 'detail': {'covered_hours': round(covered_h, 1)}}
    detail = {}
    for gw, v in usable.items():
        vals = [r for _, r in v]
        spread = max(vals) - min(vals)
        detail[gw] = {'samples': len(vals), 'spread_db': round(spread, 1), 'stdev_db': round(statistics.pstdev(vals), 2)}
        if spread > max_spread_db:
            return {'flat': False, 'reason': 'signal_varies', 'detail': detail}
    return {'flat': True, 'reason': 'flat_signal', 'detail': {'covered_hours': round(covered_h, 1), 'gateways': detail}}
