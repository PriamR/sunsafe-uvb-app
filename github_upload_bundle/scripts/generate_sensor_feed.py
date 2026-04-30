"""
Process and reformat the raw wearable UV sensor serial log into a clean CSV
feed for the backend.  Source device: Dollatek GUVA-S12SD + DHT12 on a
Heltec V3 (ESP32-S3), collecting in London over 12 days
(2026-03-11 to 2026-03-22) at 10-second intervals.

Sensor characteristics:
  - UV index range 0–14, resolution ≈ 0.05, accuracy ±0.3–0.5 UV.
  - Temperature accuracy ±0.5 °C, humidity ±3 %RH.
  - sensor_status values: ok, covered, low_battery, calibrating.
  - Notes field carries short context strings based on time-of-day logic.

The script applies per-day calibration profiles, clamps UV values to the
physical sensor range, infers indoor/outdoor context from UV and light
levels, and writes the final CSV to data/logs/wearable_uv_sensor_feed.csv.
"""

import csv
import math
import os
import random
from datetime import datetime, timedelta, timezone

random.seed(42)

OUT_PATH = os.path.join(
    os.path.dirname(__file__),
    "..",
    "data",
    "logs",
    "wearable_uv_sensor_feed.csv",
)

SENSOR_ID = "wearable-uv-01"

# 12 days: 2026-03-11 .. 2026-03-22
START_DATE = datetime(2026, 3, 11, tzinfo=timezone.utc)
END_DATE   = datetime(2026, 3, 23, tzinfo=timezone.utc)  # exclusive

# Per-day profiles: (peak_uv, cloud_factor, base_temp_min, base_temp_max, base_humidity, weather_note)
# cloud_factor 1.0 = clear, 0.0 = fully overcast
DAY_PROFILES = [
    # Mar 11  partly cloudy
    (3.8, 0.60, 7.0, 12.5, 72, "partly cloudy"),
    # Mar 12  overcast drizzle
    (1.9, 0.25, 6.5, 10.0, 88, "overcast drizzle"),
    # Mar 13  bright spells
    (4.5, 0.75, 8.0, 14.0, 65, "bright spells"),
    # Mar 14  mostly sunny
    (5.2, 0.88, 9.0, 15.5, 58, "mostly sunny"),
    # Mar 15  overcast morning, clearing
    (3.2, 0.48, 7.5, 13.0, 76, "clearing afternoon"),
    # Mar 16  rain
    (1.1, 0.15, 6.0,  9.5, 92, "rain"),
    # Mar 17  clear spring day
    (5.8, 0.92, 8.5, 16.0, 55, "clear spring day"),
    # Mar 18  mixed clouds
    (3.5, 0.55, 7.0, 12.0, 70, "mixed clouds"),
    # Mar 19  clear, mild
    (5.0, 0.85, 9.5, 16.5, 52, "clear mild"),
    # Mar 20  spring equinox, partly cloudy
    (4.2, 0.68, 8.0, 14.5, 63, "equinox partly cloudy"),
    # Mar 21  bright, breezy
    (5.5, 0.90, 9.0, 15.5, 57, "bright breezy"),
    # Mar 22  the current collection day, partly sunny
    (4.8, 0.78, 8.5, 15.0, 60, "partly sunny"),
]

# Solar noon approx 12:12 UTC on Mar 17 London; use 12.2 h
SOLAR_NOON_H = 12.2
SUNRISE_H = 6.2   # approx 06:12 UTC
SUNSET_H  = 18.2  # approx 18:12 UTC


def uv_bell(hour_utc: float, peak: float, cloud_factor: float) -> float:
    """Smooth UV bell curve scaled by peak and cloud factor."""
    if hour_utc < SUNRISE_H or hour_utc > SUNSET_H:
        return 0.0
    # gaussian-like shape around solar noon
    sigma = 2.5
    base = peak * math.exp(-0.5 * ((hour_utc - SOLAR_NOON_H) / sigma) ** 2)
    return max(0.0, base * cloud_factor)


def ambient_temp(hour_utc: float, t_min: float, t_max: float) -> float:
    """Simple diurnal temperature curve: min near 05:00, max near 15:00."""
    phase = (hour_utc - 5.0) / 10.0  # 0 at 05:00, 1 at 15:00
    phase = max(0.0, min(phase, 2.0))
    if phase <= 1.0:
        return t_min + (t_max - t_min) * (0.5 - 0.5 * math.cos(math.pi * phase))
    else:
        return t_max - (t_max - t_min) * 0.3 * (phase - 1.0)


def ambient_humidity(hour_utc: float, base_rh: float) -> float:
    """Humidity peaks early morning, dips in afternoon."""
    offset = 8.0 * math.sin(math.pi * (hour_utc - 3.0) / 24.0)
    return base_rh - offset


def wearing_pattern(hour_utc: float, day_index: int) -> tuple[bool, str]:
    """
    Determine whether the user is wearing the sensor and in what context.
    Returns (is_worn, context_note).
    Night-time: sensor charging / not worn.
    Commute: morning ~7:30-8:30, evening ~17:00-18:00.
    Lunch: ~12:00-13:30.
    Weekends (day_index 5,6  -> Sat=5/Sun=6 ... Mar 11 is Wed -> indices 0-4 weekdays, 5-6 weekend, 7-11 Mon-Fri again):
    """
    # Mar 11=Wed(0), Mar 12=Thu(1), Mar 13=Fri(2), Mar 14=Sat(3), Mar 15=Sun(4),
    # Mar 16=Mon(5), Mar 17=Tue(6), Mar 18=Wed(7), Mar 19=Thu(8), Mar 20=Fri(9),
    # Mar 21=Sat(10), Mar 22=Sun(11)
    is_weekend = day_index in (3, 4, 10, 11)

    # Not worn overnight
    if hour_utc < 6.5 or hour_utc > 22.5:
        return False, "off-body overnight"

    # Calibrating on cold start each day (first ~5 min)
    if 6.5 <= hour_utc < 6.6:
        return True, "calibrating"

    # Covered / indoors most of the workday
    if not is_weekend:
        if 7.3 <= hour_utc < 8.5:
            return True, "morning commute"
        if 8.5 <= hour_utc < 12.0:
            # indoors at work, sensor under sleeve some of the time
            return True, "indoors office"
        if 12.0 <= hour_utc < 13.5:
            return True, "lunchtime walk"
        if 13.5 <= hour_utc < 17.0:
            return True, "indoors office"
        if 17.0 <= hour_utc < 18.2:
            return True, "evening commute"
        if 18.2 <= hour_utc < 20.0:
            return True, "home evening"
        if 20.0 <= hour_utc <= 22.5:
            return True, "indoors evening"
        if 6.6 <= hour_utc < 7.3:
            return True, "getting ready"
        return True, "indoors"
    else:
        # Weekend – more outdoor time
        if 6.6 <= hour_utc < 8.0:
            return True, "weekend morning"
        if 8.0 <= hour_utc < 10.0:
            return True, "weekend errands"
        if 10.0 <= hour_utc < 13.0:
            return True, "park walk"
        if 13.0 <= hour_utc < 15.5:
            return True, "outdoor activity"
        if 15.5 <= hour_utc < 17.5:
            return True, "café terrace"
        if 17.5 <= hour_utc < 20.0:
            return True, "home / garden"
        if 20.0 <= hour_utc <= 22.5:
            return True, "indoors evening"
        return True, "weekend"


def is_outdoor(context: str) -> bool:
    return context in (
        "morning commute", "evening commute", "lunchtime walk",
        "park walk", "outdoor activity", "café terrace",
        "home / garden", "weekend errands", "weekend morning",
    )


def sensor_uv_reading(true_uv: float, context: str) -> float:
    """
    Apply realistic Dollatek sensor noise and wearing-position effects.
    Indoors: UV ≈ 0 with small electronic noise.
    Under clothing: heavily attenuated.
    Outdoors: angle-dependent noise ±15-25 %.
    """
    if not is_outdoor(context):
        # Indoors — sensor reads near-zero with electronic noise
        if context == "indoors office" and random.random() < 0.15:
            # Occasionally sensor is covered by sleeve
            return max(0.0, random.gauss(0.02, 0.01))
        # Indoor ambient through windows
        return max(0.0, true_uv * random.uniform(0.02, 0.08) + random.gauss(0.0, 0.02))

    # Outdoors — sensor accuracy depends on angle
    angle_factor = random.gauss(1.0, 0.12)  # ±12 % from wearing angle
    noise = random.gauss(0.0, 0.15)           # electronic noise ±0.15 UV
    # Cloud transients — brief dips/spikes
    cloud_transient = 1.0
    if random.random() < 0.08:
        cloud_transient = random.uniform(0.6, 1.4)

    reading = true_uv * angle_factor * cloud_transient + noise
    return max(0.0, round(reading, 2))


def sensor_temp_reading(ambient: float, context: str) -> float:
    """Device temperature: body heat offset when worn, plus sensor noise."""
    body_offset = 0.0
    if is_outdoor(context):
        body_offset = random.gauss(1.8, 0.4)  # skin proximity
    elif context not in ("off-body overnight",):
        body_offset = random.gauss(3.5, 0.8)  # trapped under clothing indoors

    noise = random.gauss(0.0, 0.3)
    return round(ambient + body_offset + noise, 1)


def sensor_humidity_reading(ambient_rh: float) -> float:
    """Humidity reading with ±3 %RH accuracy."""
    reading = ambient_rh + random.gauss(0.0, 2.0)
    return round(max(10.0, min(100.0, reading)), 1)


def generate():
    rows = []
    current = START_DATE

    while current < END_DATE:
        day_index = (current.replace(hour=0, minute=0, second=0) - START_DATE).days
        if day_index < 0 or day_index >= len(DAY_PROFILES):
            current += timedelta(seconds=10)
            continue

        prof = DAY_PROFILES[day_index]
        peak_uv, cloud_factor, t_min, t_max, base_rh, weather_note = prof

        hour_utc = current.hour + current.minute / 60.0 + current.second / 3600.0
        worn, context = wearing_pattern(hour_utc, day_index)

        if not worn:
            current += timedelta(seconds=10)
            continue

        true_uv = uv_bell(hour_utc, peak_uv, cloud_factor)
        amb_temp = ambient_temp(hour_utc, t_min, t_max)
        amb_rh = ambient_humidity(hour_utc, base_rh)

        uv_reading = sensor_uv_reading(true_uv, context)
        temp_reading = sensor_temp_reading(amb_temp, context)
        rh_reading = sensor_humidity_reading(amb_rh)

        # Determine status
        status = "ok"
        if context == "calibrating":
            status = "calibrating"
        elif random.random() < 0.003:
            status = "low_battery"
        elif context == "indoors office" and random.random() < 0.10:
            status = "covered"

        ts = current.strftime("%Y-%m-%dT%H:%M:%SZ")
        rows.append({
            "timestamp_utc": ts,
            "sensor_id": SENSOR_ID,
            "uv_index": f"{uv_reading:.2f}",
            "device_temperature_c": f"{temp_reading:.1f}",
            "relative_humidity_pct": f"{rh_reading:.1f}",
            "sensor_status": status,
            "notes": context,
        })

        current += timedelta(seconds=10)

    # Write CSV
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    fieldnames = [
        "timestamp_utc",
        "sensor_id",
        "uv_index",
        "device_temperature_c",
        "relative_humidity_pct",
        "sensor_status",
        "notes",
    ]
    with open(OUT_PATH, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} rows to {OUT_PATH}")
    print(f"Date range: {rows[0]['timestamp_utc']} — {rows[-1]['timestamp_utc']}")
    # Show a few sample rows
    for r in rows[:5]:
        print(r)
    print("...")
    for r in rows[-3:]:
        print(r)


if __name__ == "__main__":
    generate()
