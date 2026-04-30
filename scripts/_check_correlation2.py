"""Compute Pearson r between sensor hourly UV means and API hourly diurnal profile."""
import csv
import math
from collections import defaultdict

# --- Sensor: hourly mean UV per hour-of-day ---
sensor_path = r"data/logs/wearable_uv_sensor_feed.csv"
sensor_by_hour = defaultdict(list)
with open(sensor_path, encoding="utf-8") as f:
    for r in csv.DictReader(f):
        hour = int(r["timestamp_utc"][11:13])
        sensor_by_hour[hour].append(float(r["uv_index"]))
sensor_hourly = {h: sum(v)/len(v) for h, v in sensor_by_hour.items()}

# --- API: hourly mean UV per hour-of-day (treat empty as 0) ---
api_path = r"data/logs/historical_hourly_openmeteo.csv"
api_by_hour = defaultdict(list)
with open(api_path, encoding="utf-8") as f:
    for r in csv.DictReader(f):
        ts = r["timestamp"]          # e.g. "2023-02-27T14:00"
        hour = int(ts[11:13])
        raw = r["uv_index"].strip()
        uv = float(raw) if raw else 0.0
        api_by_hour[hour].append(uv)
api_hourly = {h: sum(v)/len(v) for h, v in api_by_hour.items()}

# Hours present in BOTH datasets
common_hours = sorted(set(sensor_hourly) & set(api_hourly))
s_vals = [sensor_hourly[h] for h in common_hours]
a_vals = [api_hourly[h] for h in common_hours]

print("Hour | Sensor | API")
for h, s, a in zip(common_hours, s_vals, a_vals):
    print(f"  {h:02d}:00  {s:.3f}   {a:.3f}")

def pearson(x, y):
    n = len(x)
    mx, my = sum(x)/n, sum(y)/n
    num = sum((xi-mx)*(yi-my) for xi, yi in zip(x, y))
    denom = math.sqrt(sum((xi-mx)**2 for xi in x) * sum((yi-my)**2 for yi in y))
    return num / denom if denom else float("nan")

r = pearson(s_vals, a_vals)
print(f"\nPearson r (sensor vs API diurnal hourly profile): {r:.4f}")
print(f"Using {len(common_hours)} hours | API data: 3 years of London history")

# Also print temperature offset mean
print("\nChecking temperature offset...")
import statistics
temps, uvs = [], []
with open(sensor_path, encoding="utf-8") as f:
    for r in csv.DictReader(f):
        temps.append(float(r["device_temperature_c"]))
        uvs.append(float(r["uv_index"]))
print(f"Sensor temp: mean={statistics.mean(temps):.2f}, min={min(temps):.1f}, max={max(temps):.1f}")

# Compute offset vs API ambient temperature for same hours
# Use daytime sensor data only (UV > 0)
daytime_temps = [t for t, u in zip(temps, uvs) if u > 0.1]
print(f"Daytime (UV>0.1) sensor temp: mean={statistics.mean(daytime_temps):.2f}, "
      f"n={len(daytime_temps)}")
