"""Unit tests for the dependency-free rule modules. They load the files by path so they
run without Flask installed (the existing tests need the full web stack)."""
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / 'app'


def load(name):
    spec = importlib.util.spec_from_file_location(name, APP / f'{name}.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fr = load('fleet_rules')
lr = load('livestock_rules')
T0 = datetime(2026, 11, 30, 6, 0, tzinfo=timezone.utc)


# ---- engine cut -----------------------------------------------------------
def cut(**kw):
    base = dict(action='OUTPUT_ON', channel='DO1', cut_channel='DO1', role='customer_admin',
                confirmed=True, speed_kmh=0.0, fix_age_s=30)
    base.update(kw)
    return fr.engine_cut_decision(**base)


def test_cut_allowed_when_stopped_confirmed_admin():
    assert cut()[0] is True

def test_cut_blocked_when_moving():
    ok, why = cut(speed_kmh=40); assert not ok and '40 km/h' in why

def test_cut_blocked_at_just_over_limit_and_allowed_at_limit():
    assert not cut(speed_kmh=5.1)[0] and cut(speed_kmh=5.0)[0]

def test_cut_blocked_without_confirmation():
    assert not cut(confirmed=False)[0]

def test_cut_blocked_for_non_admin():
    assert not cut(role='viewer')[0]

def test_cut_blocked_without_gps_or_with_stale_fix():
    assert not cut(speed_kmh=None, fix_age_s=None)[0]
    assert not cut(fix_age_s=121)[0]

def test_pulse_blocked_on_cut_channel():
    assert not cut(action='OUTPUT_PULSE')[0]

def test_restore_always_allowed_even_moving_or_no_gps():
    assert cut(action='OUTPUT_OFF', speed_kmh=90, role='viewer', confirmed=False, fix_age_s=None)[0]

def test_other_channels_unaffected():
    assert cut(channel='DO2', speed_kmh=90, confirmed=False)[0]
    assert fr.engine_cut_decision('OUTPUT_ON', 'DO1', None, 'viewer', False, 90, 10)[0]


# ---- driving score / report ------------------------------------------------
def test_driving_score_matches_existing_formula():
    assert fr.driving_score({}) == 100
    assert fr.driving_score({'HARSH_BRAKING': 2, 'SEVERE_BRAKING': 1, 'HARSH_ACCELERATION': 1}) == 100 - 6 - 6 - 2
    assert fr.driving_score({'ROLLOVER_DETECTED': 5}) == 0

def pts(coords, step_s=60, speed=40, acc=10):
    return [dict(t=T0 + timedelta(seconds=i * step_s), lat=la, lon=lo, speed=speed, acc=acc) for i, (la, lo) in enumerate(coords)]

def test_distance_about_right():
    # ~0.009 deg latitude = ~1 km; 10 steps of 0.0009 deg ~ 100 m each, 60 s apart = 6 km/h
    coords = [(-26.70 - i * 0.0009, 27.80) for i in range(11)]
    s = fr.summarise_points(pts(coords, speed=6))
    assert 0.95 <= s['distance_km'] <= 1.05, s

def test_poor_accuracy_and_gps_jump_excluded():
    coords = [(-26.70, 27.80), (-26.7009, 27.80), (-25.0, 28.5), (-26.7018, 27.80)]
    p = pts(coords, speed=6)
    p[1]['acc'] = 200                      # rejected by accuracy
    s = fr.summarise_points(p)
    assert s['fixes_rejected_accuracy'] == 1
    assert s['jumps_ignored'] >= 1
    assert s['distance_km'] < 1.0

def test_stationary_drift_not_counted():
    coords = [(-26.70 + (i % 2) * 0.00005, 27.80) for i in range(20)]   # ~5 m wobble
    s = fr.summarise_points(pts(coords, speed=0))
    assert s['distance_km'] == 0 and s['drift_ignored'] > 0

def test_rank_and_text_do_not_invent_scores():
    rows = [dict(name='B', distance_km=10, score=None, events=0, max_speed_kmh=80),
            dict(name='A', distance_km=5, score=90, events=2, max_speed_kmh=100)]
    assert [r['name'] for r in fr.rank_vehicles(rows)] == ['A', 'B']
    text = fr.weekly_report_text('Acme', T0, T0 + timedelta(days=7), rows)
    assert 'Acme' in text and ' -' in text and 'Total distance: 15.0 km' in text
    assert 'No vehicles' in fr.weekly_report_text('Acme', T0, T0, [])


# ---- LoRaWAN uplink parsing --------------------------------------------------
CHIRP = {"deduplicationId": "x", "time": "2026-11-30T06:00:00.5+00:00",
         "deviceInfo": {"devEui": "0101010101010101"}, "fCnt": 7, "fPort": 1, "data": "qg==",
         "rxInfo": [{"gatewayId": "0016c001f153a14c", "rssi": -36, "snr": 10.5},
                    {"gatewayId": "0016c001f153a14d", "rssi": -91, "snr": -2.0}]}
TTN = {"end_device_ids": {"dev_eui": "70B3D57ED005B89A"}, "received_at": "2026-11-30T06:00:00Z",
       "uplink_message": {"f_cnt": 1834, "decoded_payload": {"battery_pct": 88, "movement_state": "still"},
                          "rx_metadata": [{"gateway_ids": {"eui": "AA555A0000000101"}, "rssi": -68, "snr": 9.2},
                                          {"gateway_ids": {"eui": "AA555A0000000102"}, "channel_rssi": -80}]}}

def test_parse_chirpstack():
    p, why = lr.parse_lorawan_uplink(CHIRP, 'up')
    assert why == 'ok' and p['dev_eui'] == '0101010101010101' and p['f_cnt'] == 7
    assert [o['gateway_eui'] for o in p['observations']] == ['0016C001F153A14C', '0016C001F153A14D']
    assert p['observations'][1]['rssi'] == -91 and p['kind'] == 'chirpstack'

def test_parse_ttn_with_decoder_and_channel_rssi_fallback():
    p, why = lr.parse_lorawan_uplink(TTN)
    assert why == 'ok' and p['battery_pct'] == 88 and p['movement_state'] == 'STILL'
    assert p['observations'][1]['rssi'] == -80 and p['f_cnt'] == 1834

def test_parse_works_without_any_decoder():
    p, _ = lr.parse_lorawan_uplink(CHIRP, 'up')
    assert p['battery_pct'] is None and p['movement_state'] == 'UNKNOWN'

def test_parse_rejects_bad_input_safely():
    assert lr.parse_lorawan_uplink(CHIRP, 'join')[1] == 'not_an_uplink_event'
    assert lr.parse_lorawan_uplink([], None)[1] == 'payload_not_object'
    assert lr.parse_lorawan_uplink({'foo': 1})[1] == 'unrecognised_format'
    bad = dict(CHIRP, deviceInfo={'devEui': '12'}); assert lr.parse_lorawan_uplink(bad, 'up')[1] == 'dev_eui_missing_or_invalid'
    none = dict(CHIRP, rxInfo=[]); assert lr.parse_lorawan_uplink(none, 'up')[1] == 'no_gateway_observations'
    assert lr.parse_lorawan_uplink(dict(CHIRP, fCnt=None), 'up')[0]['f_cnt'] == 0


# ---- flat signal -------------------------------------------------------------
def series(values, gw=1, every_min=30, start=None):
    start = start or (T0 - timedelta(hours=6))
    return [(gw, start + timedelta(minutes=every_min * i), v) for i, v in enumerate(values)]

NOW = T0 + timedelta(hours=1)

def test_flat_signal_flagged():
    r = lr.analyse_flat_signal(series([-90, -91, -90, -90, -91, -90, -90, -91, -90, -91, -90, -90]), T0 - timedelta(hours=6), NOW)
    assert r['flat'] and r['reason'] == 'flat_signal'

def test_varying_signal_not_flagged():
    r = lr.analyse_flat_signal(series([-90, -80, -95, -70, -88, -76, -92, -85, -79, -94, -83, -90]), T0 - timedelta(hours=6), NOW)
    assert not r['flat'] and r['reason'] == 'signal_varies'

def test_too_few_samples_or_short_window_not_flagged():
    assert lr.analyse_flat_signal(series([-90] * 3), T0 - timedelta(hours=6), NOW)['reason'] == 'not_enough_samples'
    short = series([-90] * 8, every_min=5, start=NOW - timedelta(minutes=40))
    assert lr.analyse_flat_signal(short, NOW - timedelta(hours=1), NOW)['reason'] == 'window_too_short'

def test_samples_before_window_ignored():
    old_varied = series([-60, -100, -70, -95, -65, -99], start=T0 - timedelta(hours=12))
    flat_now = series([-90] * 12)
    assert lr.analyse_flat_signal(old_varied + flat_now, T0 - timedelta(hours=6), NOW)['flat']

def test_one_noisy_gateway_blocks_the_flag():
    a = series([-90] * 12, gw=1); b = series([-80, -95, -70, -90, -85, -75, -92, -78, -88, -97, -72, -90], gw=2)
    assert not lr.analyse_flat_signal(a + b, T0 - timedelta(hours=6), NOW)['flat']
