"""Display-only validation of the latest accepted map position."""
from math import isfinite


def gps_snapshot(newest_first, now, aware):
    for row in newest_first:
        age = (now - aware(row.sampled_at)).total_seconds()
        if age < 0:
            continue
        lat, lon, accuracy = row.latitude, row.longitude, row.accuracy_m
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        if abs(lat) < .000001 and abs(lon) < .000001:
            continue
        if accuracy is not None and (not isfinite(accuracy) or not 0 <= accuracy <= 50):
            continue
        return row, int(age)
    return None, None


def age_label(seconds):
    if seconds is None:
        return ''
    for unit, divisor in (('day', 86400), ('hour', 3600), ('minute', 60), ('second', 1)):
        if seconds >= divisor or divisor == 1:
            value = seconds // divisor
            return f'{value} {unit}{"s" if value != 1 else ""} ago'
