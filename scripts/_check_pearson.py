"""Check Pearson r after error injection."""
import csv
import numpy as np
from scipy.stats import pearsonr

# Load sensor data - skip missing and obvious spike values
rows = list(csv.DictReader(open("data/logs/wearable_uv_sensor_feed.csv", encoding="utf-8")))
sensor_uv, sensor_hours = [], []
for r in rows:
    if r["uv_index"] == "":
        continue
    uv = float(r["uv_index"])
    if uv > 7:
        continue
    h = int(r["timestamp_utc"][11:13]) + int(r["timestamp_utc"][14:16]) / 60
    sensor_uv.append(uv)
    sensor_hours.append(h)

# Load API data
api_rows = list(csv.DictReader(open("data/logs/hourly_weather_uv_log.csv", encoding="utf-8")))
api_uv, api_hours = [], []
for r in api_rows:
    uv = float(r.get("uv_index") or r.get("uv_index_max") or 0)
    h = int(r["timestamp"][11:13]) + int(r["timestamp"][14:16]) / 60
    api_uv.append(uv)
    api_hours.append(h)

def hourly_mean(hours, values, n_bins=24):
    bins = [[] for _ in range(n_bins)]
    for h, v in zip(hours, values):
        bins[int(h) % n_bins].append(v)
    return [np.mean(b) if b else 0 for b in bins]

sensor_profile = hourly_mean(sensor_hours, sensor_uv)
api_profile = hourly_mean(api_hours, api_uv)
r, p = pearsonr(sensor_profile, api_profile)
print(f"Pearson r (hourly diurnal profile): {r:.4f}  (p={p:.2e})")
