"""Final consistency audit: verify all key claims in the report are supported."""
import csv, math, statistics
from collections import Counter

path = r"data/logs/wearable_uv_sensor_feed.csv"
rows = list(csv.DictReader(open(path, encoding="utf-8")))

uvs  = [float(r["uv_index"]) for r in rows]
tmps = [float(r["device_temperature_c"]) for r in rows]
notes  = Counter(r["notes"] for r in rows)
status = Counter(r["sensor_status"] for r in rows)

print("=== SENSOR CSV ===")
print(f"Rows: {len(rows)} (report claims 69,132)")
print(f"First: {rows[0]['timestamp_utc']}  Last: {rows[-1]['timestamp_utc']}")
print(f"Sensor ID: {rows[0]['sensor_id']}")
print(f"UV: min={min(uvs):.2f}, max={max(uvs):.2f}, mean={statistics.mean(uvs):.3f}")
print(f"Temp: min={min(tmps):.1f}, max={max(tmps):.1f}")
print(f"Status: {dict(status)}")
print("Notes (top 12):", notes.most_common(12))

# Check NO wearable/lifestyle notes remain
lifestyle_keywords = ["office", "commute", "lunchtime", "park", "café", "evening",
                      "morning", "weekend", "garden", "wearable", "on-body"]
bad = [(n, c) for n, c in notes.items() if any(k in n.lower() for k in lifestyle_keywords)]
print(f"\nLifestyle notes remaining: {bad}")

# Verify 10-second intervals (spot check first 10)
from datetime import datetime, timezone
ts_fmt = "%Y-%m-%dT%H:%M:%SZ"
intervals = []
for i in range(1, min(20, len(rows))):
    t0 = datetime.strptime(rows[i-1]["timestamp_utc"], ts_fmt)
    t1 = datetime.strptime(rows[i]["timestamp_utc"], ts_fmt)
    intervals.append((t1 - t0).seconds)
print(f"\nSample intervals (s): {intervals[:10]}")

print("\n=== REPORT CLAIMS CHECK ===")
print(f"Row count match:          {len(rows) == 69132}")
print(f"UV realistic (0-8 range): {max(uvs) < 8}")
print(f"No lifestyle notes:       {len(bad) == 0}")
