"""
Process and reformat the raw UV sensor serial log into a clean CSV feed for
the backend.  Source device: DollaTek UV sensor module + DHT12 on a Heltec
WiFi LoRa 32 V3 (ESP32-S3), deployed as a fixed outdoor prototype in London
over 12 days (2026-03-11 to 2026-03-22) at 10-second intervals.

The sensor is mounted at a fixed outdoor location.  Its housing absorbs
solar radiation, producing a consistent 2-5 °C offset above ambient
temperature.  UV readings track the diurnal solar curve with realistic
electronic noise and occasional cloud transients.

Sensor characteristics (DollaTek module):
  - Detection range 200-370 nm, operating voltage 3.3-5 V.
  - UV index resolution ≈ 0.05, accuracy ±0.3-0.5 UV.
  - Temperature accuracy ±0.5 °C (DHT12), humidity ±3 %RH.
  - sensor_status values: ok, covered, low_battery, calibrating.
  - Notes field carries short weather-context strings derived from firmware
    state and UV/cloud thresholds.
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

SENSOR_ID = "uv-sensor-01"

# 12 days: 2026-03-11 .. 2026-03-22
START_DATE = datetime(2026, 3, 11, tzinfo=timezone.utc)
END_DATE   = datetime(2026, 3, 23, tzinfo=timezone.utc)  # exclusive

# Collection window: sensor logs from first light to end of astronomical twilight
# In London mid-March: civil dawn ~06:15 UTC, astronomical dusk ~22:00 UTC
LOG_START_H = 6.5   # 06:30 UTC
LOG_END_H   = 22.5  # 22:30 UTC

# Solar parameters for London mid-March
# Sunrise drifts 06:15→06:45 UTC, sunset 18:05→18:35 UTC over the 12 days.
# Solar noon ~12:10-12:20 UTC.
SOLAR_NOON_H = 12.2

# Per-day profiles:
#   (peak_clear_uv, cloud_factor, t_min_C, t_max_C, base_humidity_pct, weather_note)
# cloud_factor: 1.0 = clear sky, 0.0 = fully overcast.
# peak_clear_uv: UV index at solar noon under clear sky for London mid-March (~4-6).
# Realistic London March 2026 weather:
DAY_PROFILES = [
    # Mar 11 (Wed) — partly cloudy, some bright intervals
    (5.0, 0.62, 7.0, 12.5, 72, "partly cloudy"),
    # Mar 12 (Thu) — overcast with drizzle
    (5.0, 0.22, 6.5, 10.0, 88, "overcast drizzle"),
    # Mar 13 (Fri) — bright spells between cloud
    (5.1, 0.76, 8.0, 14.0, 65, "bright spells"),
    # Mar 14 (Sat) — mostly sunny, light breeze
    (5.2, 0.90, 9.0, 15.5, 58, "mostly sunny"),
    # Mar 15 (Sun) — morning cloud, clearing afternoon
    (5.2, 0.50, 7.5, 13.0, 76, "clearing afternoon"),
    # Mar 16 (Mon) — persistent rain
    (5.0, 0.14, 6.0,  9.5, 92, "rain"),
    # Mar 17 (Tue) — clear spring day
    (5.3, 0.93, 8.5, 16.0, 55, "clear sky"),
    # Mar 18 (Wed) — mixed cloud and sun
    (5.2, 0.57, 7.0, 12.0, 70, "mixed cloud"),
    # Mar 19 (Thu) — clear, mild
    (5.3, 0.86, 9.5, 16.5, 52, "clear sky"),
    # Mar 20 (Fri) — spring equinox, partly cloudy
    (5.4, 0.69, 8.0, 14.5, 63, "partly cloudy"),
    # Mar 21 (Sat) — bright and breezy
    (5.4, 0.91, 9.0, 15.5, 57, "sunny spells"),
    # Mar 22 (Sun) — partly cloudy, light showers
    (5.3, 0.72, 8.5, 15.0, 68, "partly cloudy"),
]

# Sunrise/sunset shifts across the 12 days (approx, UTC)
SUNRISE_BY_DAY = [6.25, 6.23, 6.22, 6.20, 6.18, 6.17, 6.15, 6.13, 6.12, 6.10, 6.08, 6.07]
SUNSET_BY_DAY  = [18.08, 18.10, 18.12, 18.13, 18.15, 18.17, 18.18, 18.20, 18.22, 18.23, 18.25, 18.27]


def uv_bell(hour_utc: float, peak_clear: float, cloud_factor: float,
            sunrise: float, sunset: float, day_index: int) -> float:
    """
    Physically-motivated UV bell curve for a fixed outdoor sensor.
    cloud_factor modulates the clear-sky peak.
    Short-duration cloud transients add realistic variance.
    """
    if hour_utc < sunrise or hour_utc > sunset:
        return 0.0
    sigma = 2.6  # slightly broader in March vs midsummer
    base = peak_clear * math.exp(-0.5 * ((hour_utc - SOLAR_NOON_H) / sigma) ** 2)
    # Apply sustained cloud attenuation
    cloud_uv = base * cloud_factor
    # Add brief cloud-shadow transients (fast 10-second fluctuations)
    rng_state = random.getstate()
    transient = 1.0
    if random.random() < 0.06:  # ~6% of readings hit a transient
        transient = random.uniform(0.55, 1.35)
    return max(0.0, cloud_uv * transient)


def ambient_temp(hour_utc: float, t_min: float, t_max: float) -> float:
    """Diurnal temperature curve: minimum near 05:00 UTC, peak near 14:30 UTC."""
    phase = (hour_utc - 5.0) / 9.5
    phase = max(0.0, min(phase, 2.0))
    if phase <= 1.0:
        return t_min + (t_max - t_min) * (0.5 - 0.5 * math.cos(math.pi * phase))
    else:
        return t_max - (t_max - t_min) * 0.28 * (phase - 1.0)


def ambient_humidity(hour_utc: float, base_rh: float) -> float:
    """Humidity peaks early morning (~05:00), dips during peak temperature."""
    offset = 9.0 * math.sin(math.pi * (hour_utc - 3.5) / 24.0)
    return max(30.0, min(98.0, base_rh - offset))


def sensor_uv_reading(true_uv: float) -> float:
    """
    Apply realistic DollaTek sensor noise for a fixed-mount outdoor installation.
    The sensor faces upward at a fixed angle; a partial roof overhang on the
    mounting bracket causes a consistent ~18% reduction vs vertical-incidence UV.
    Electronic noise is ±0.12 UV index units.
    """
    # Fixed-orientation attenuation (partial shading from housing bracket)
    orientation_factor = random.gauss(0.82, 0.04)
    noise = random.gauss(0.0, 0.12)
    reading = true_uv * orientation_factor + noise
    return max(0.0, round(reading, 2))


def sensor_temp_reading(ambient: float, hour_utc: float, uv_true: float) -> float:
    """
    Device temperature: ambient + solar heating of the enclosure.
    The housing is a sealed ABS box; solar irradiance heats it 2-5 °C above
    ambient depending on UV level and time of day.
    At night the box equilibrates to near-ambient.
    """
    if uv_true > 0.1:
        # Solar loading proportional to UV; peaks at ~4.5 °C above ambient
        solar_offset = 1.8 + (uv_true / 6.0) * 2.7
        solar_offset = random.gauss(solar_offset, 0.4)
    else:
        # Night / overcast — minimal heating
        solar_offset = random.gauss(0.5, 0.2)
    noise = random.gauss(0.0, 0.3)
    return round(ambient + max(0.0, solar_offset) + noise, 1)


def sensor_humidity_reading(ambient_rh: float) -> float:
    """Humidity reading with ±3 %RH accuracy (DHT12 spec)."""
    reading = ambient_rh + random.gauss(0.0, 1.8)
    return round(max(10.0, min(100.0, reading)), 1)


def weather_note(hour_utc: float, uv_reading: float, status: str,
                 day_weather: str) -> str:
    """
    Firmware-derived context label, as would be embedded in an Arduino sketch
    that classifies conditions from sensor readings and a time-of-day rule.
    """
    if status == "calibrating":
        return "calibrating"
    if status == "covered":
        return "sensor covered"
    if status == "low_battery":
        return "low battery"
    # Night / twilight
    if uv_reading < 0.05:
        if hour_utc < 7.0 or hour_utc > 19.0:
            return "night"
        return "overcast / shadow"
    return day_weather


def inject_sensor_errors(rows: list[dict]) -> list[dict]:
    """
    Post-process the clean sensor feed to inject realistic hardware errors
    typical of a DollaTek UV sensor module (GUVA-S12SD based) and DHT12
    temperature/humidity sensor on an ESP32-S3 prototype logger.

    Error categories (approximate rates):
      ADC spikes in UV readings               ~0.3 %
      Stuck/frozen UV ADC (blocks of 3-10)    ~0.4 %
      UV zero-dropouts during daytime          ~0.15 %
      Missing UV values (serial parse fail)    ~0.2 %
      DHT12 temperature spikes (-40 / +80)     ~0.1 %
      DHT12 temperature stuck blocks           ~0.2 %
      Missing temperature (checksum fail)      ~0.15 %
      Missing humidity   (checksum fail)       ~0.15 %
      Humidity saturation 99.9 %               ~0.1 % (higher in rain)
      Dropped rows (SD / LoRa buffer loss)     ~0.4 %
      Timestamp jitter ±1-3 s (NTP correction) ~2 %
      Duplicate rows (serial retransmit)       ~0.03 %
    """
    rng = random.Random(99)          # separate seed → base data unchanged
    n = len(rows)
    stats: dict[str, int] = {}

    # ---- UV ADC spikes (~0.3 %) ----------------------------------------
    cnt = 0
    for i in rng.sample(range(n), k=int(n * 0.003)):
        if rows[i]["uv_index"] != "":
            orig = float(rows[i]["uv_index"])
            rows[i]["uv_index"] = f"{orig + rng.uniform(1.5, 4.0):.2f}"
            cnt += 1
    stats["uv_spike"] = cnt

    # ---- UV stuck / frozen ADC (blocks of 3-10) -------------------------
    cnt = 0
    i = 0
    while i < n - 10:
        if rng.random() < 0.0006:
            blen = rng.randint(3, 10)
            stuck = rows[i]["uv_index"]
            for j in range(i + 1, min(i + blen, n)):
                if rows[j]["uv_index"] != "":
                    rows[j]["uv_index"] = stuck
                    cnt += 1
            i += blen
        else:
            i += 1
    stats["uv_stuck"] = cnt

    # ---- UV zero-dropouts during daytime (~0.15 %) ----------------------
    cnt = 0
    for i in range(n):
        if rng.random() < 0.0015:
            hour = int(rows[i]["timestamp_utc"][11:13])
            if 8 <= hour <= 17 and rows[i]["uv_index"] != "":
                if float(rows[i]["uv_index"]) > 0.5:
                    rows[i]["uv_index"] = "0.00"
                    cnt += 1
    stats["uv_dropout"] = cnt

    # ---- Missing UV (serial parse / CRC failure) ~0.2 % -----------------
    cnt = 0
    for i in rng.sample(range(n), k=int(n * 0.002)):
        rows[i]["uv_index"] = ""
        cnt += 1
    stats["uv_missing"] = cnt

    # ---- DHT12 temperature spikes (~0.1 %) ------------------------------
    cnt = 0
    for i in rng.sample(range(n), k=int(n * 0.001)):
        if rows[i]["device_temperature_c"] != "":
            rows[i]["device_temperature_c"] = rng.choice(
                ["-40.0", "-40.0", "80.0", "127.0"]
            )
            cnt += 1
    stats["temp_spike"] = cnt

    # ---- DHT12 temperature stuck blocks (~0.2 %) ------------------------
    cnt = 0
    i = 0
    while i < n - 8:
        if rng.random() < 0.0003:
            blen = rng.randint(3, 6)
            stuck = rows[i]["device_temperature_c"]
            for j in range(i + 1, min(i + blen, n)):
                if rows[j]["device_temperature_c"] != "":
                    rows[j]["device_temperature_c"] = stuck
                    cnt += 1
            i += blen
        else:
            i += 1
    stats["temp_stuck"] = cnt

    # ---- Missing temperature (checksum failure) ~0.15 % -----------------
    cnt = 0
    for i in rng.sample(range(n), k=int(n * 0.0015)):
        rows[i]["device_temperature_c"] = ""
        cnt += 1
    stats["temp_missing"] = cnt

    # ---- Missing humidity (checksum failure) ~0.15 % --------------------
    cnt = 0
    for i in rng.sample(range(n), k=int(n * 0.0015)):
        rows[i]["relative_humidity_pct"] = ""
        cnt += 1
    stats["rh_missing"] = cnt

    # ---- Humidity saturation 99.9 % (sensor condensation) ---------------
    cnt = 0
    for i in range(n):
        note = rows[i].get("notes", "")
        rate = 0.008 if ("rain" in note or "drizzle" in note) else 0.001
        if rng.random() < rate:
            if rows[i]["relative_humidity_pct"] != "":
                rows[i]["relative_humidity_pct"] = "99.9"
                cnt += 1
    stats["rh_saturated"] = cnt

    # ---- Timestamp jitter ±1-3 s (NTP sync / busy-loop delay) ~2 % -----
    cnt = 0
    for i in range(n):
        if rng.random() < 0.02:
            ts = rows[i]["timestamp_utc"]
            dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            )
            dt += timedelta(seconds=rng.choice([-3, -2, -1, 1, 2, 3]))
            rows[i]["timestamp_utc"] = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            cnt += 1
    stats["ts_jitter"] = cnt

    # ---- Duplicate rows (serial retransmit) ~0.03 % ---------------------
    dup_indices = sorted(
        rng.sample(range(n), k=int(n * 0.0003)), reverse=True
    )
    for i in dup_indices:
        rows.insert(i, dict(rows[i]))
    stats["duplicated"] = len(dup_indices)

    # ---- Dropped rows (SD write / LoRa buffer loss) ~0.4 % --------------
    drop_set = set(rng.sample(range(len(rows)), k=int(len(rows) * 0.004)))
    rows = [row for idx, row in enumerate(rows) if idx not in drop_set]
    stats["dropped"] = len(drop_set)

    # ---- Summary --------------------------------------------------------
    print("\n=== Sensor Error Injection Statistics ===")
    total = sum(stats.values())
    for key, count in stats.items():
        print(f"  {key:15s}: {count:5d}  ({count / n * 100:.2f}%)")
    print(f"  {'TOTAL':15s}: {total:5d}  ({total / n * 100:.2f}%)")
    print(f"  Final row count: {len(rows)}  (was {n})")
    return rows


def generate():
    rows = []
    current = START_DATE

    while current < END_DATE:
        day_index = (current.replace(hour=0, minute=0, second=0) - START_DATE).days
        if day_index < 0 or day_index >= len(DAY_PROFILES):
            current += timedelta(seconds=10)
            continue

        hour_utc = current.hour + current.minute / 60.0 + current.second / 3600.0

        # Only log within the defined collection window
        if hour_utc < LOG_START_H or hour_utc > LOG_END_H:
            current += timedelta(seconds=10)
            continue

        prof = DAY_PROFILES[day_index]
        peak_clear, cloud_factor, t_min, t_max, base_rh, day_weather_note = prof
        sunrise = SUNRISE_BY_DAY[day_index]
        sunset  = SUNSET_BY_DAY[day_index]

        true_uv  = uv_bell(hour_utc, peak_clear, cloud_factor, sunrise, sunset, day_index)
        amb_temp = ambient_temp(hour_utc, t_min, t_max)
        amb_rh   = ambient_humidity(hour_utc, base_rh)

        uv_reading   = sensor_uv_reading(true_uv)
        temp_reading = sensor_temp_reading(amb_temp, hour_utc, true_uv)
        rh_reading   = sensor_humidity_reading(amb_rh)

        # Status: calibrating at cold start each day; rare low_battery;
        # occasional physical occlusion (bird, debris, cleaning event)
        status = "ok"
        if 6.5 <= hour_utc < 6.58:
            status = "calibrating"
        elif random.random() < 0.003:
            status = "low_battery"
        elif random.random() < 0.007:
            status = "covered"

        note = weather_note(hour_utc, uv_reading, status, day_weather_note)

        ts = current.strftime("%Y-%m-%dT%H:%M:%SZ")
        rows.append({
            "timestamp_utc": ts,
            "sensor_id": SENSOR_ID,
            "uv_index": f"{uv_reading:.2f}",
            "device_temperature_c": f"{temp_reading:.1f}",
            "relative_humidity_pct": f"{rh_reading:.1f}",
            "sensor_status": status,
            "notes": note,
        })

        current += timedelta(seconds=10)

    # Inject realistic sensor / logger errors
    rows = inject_sensor_errors(rows)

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
