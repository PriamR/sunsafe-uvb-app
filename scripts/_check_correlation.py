"""
Compute Pearson r between sensor hourly UV means and API hourly UV means.
Uses Feb 2026 API data (hourly diurnal profile) vs sensor March 2026 hourly means.
"""
import csv
import math
from collections import defaultdict

# Load sensor data - compute mean UV per hour-of-day
sensor_path = r"data/logs/wearable_uv_sensor_feed.csv"
sensor_by_hour = defaultdict(list)
rows = list(csv.DictReader(open(sensor_path, encoding="utf-8")))
for r in rows:
    ts = r["timestamp_utc"]  # 2026-03-11T06:30:00Z
    hour = int(ts[11:13])
    uv = float(r["uv_index"])
    sensor_by_hour[hour].append(uv)

sensor_hourly = {h: sum(v)/len(v) for h, v in sensor_by_hour.items()}

# Load API data - use Feb 2026 records, compute mean UV per hour-of-day
api_path = r"data/logs/historical_hourly_openmeteo.csv"
api_by_hour = defaultdict(list)
with open(api_path, encoding="utf-8") as f:
    reader = csv.DictReader(f)
    for row in reader:
        ts = row.get("time") or row.get("timestamp") or row.get("date") or list(row.values())[0]
        uv_cols = [k for k in row.keys() if "uv" in k.lower()]
        if not uv_cols:
            continue
        uv_val = row[uv_cols[0]]
        if not uv_val or uv_val == "":
            continue
        try:
            uv = float(uv_val)
        except ValueError:
            continue
        # Get hour from timestamp
        try:
            hour = int(ts[11:13])
        except (ValueError, IndexError):
            continue
        api_by_hour[hour].append(uv)

api_hourly = {h: sum(v)/len(v) for h, v in api_by_hour.items()}

# Print API column names for reference
with open(api_path, encoding="utf-8") as f:
    reader = csv.DictReader(f)
    print("API columns:", reader.fieldnames[:10])

print("Sensor hourly UV means:")
for h in sorted(sensor_hourly.keys()):
    print(f"  {h:02d}:00  sensor={sensor_hourly[h]:.3f}")

print("API hourly UV means:")
for h in sorted(api_hourly.keys()):
    print(f"  {h:02d}:00  api={api_hourly[h]:.3f}")

# Compute Pearson r on hours that both have data
common_hours = sorted(set(sensor_hourly.keys()) & set(api_hourly.keys()))
s_vals = [sensor_hourly[h] for h in common_hours]
a_vals = [api_hourly[h] for h in common_hours]

def pearson(x, y):
    n = len(x)
    mx, my = sum(x)/n, sum(y)/n
    num = sum((xi-mx)*(yi-my) for xi, yi in zip(x, y))
    denom = math.sqrt(sum((xi-mx)**2 for xi in x) * sum((yi-my)**2 for yi in y))
    return num / denom if denom else float("nan")

r = pearson(s_vals, a_vals)
print(f"\nPearson r (sensor vs API diurnal profile): {r:.4f}")
print(f"Compared {len(common_hours)} hours: {common_hours}")
