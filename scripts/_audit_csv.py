import csv, collections, statistics

path = r"data/logs/wearable_uv_sensor_feed.csv"
rows = list(csv.DictReader(open(path, encoding="utf-8")))
print(f"Rows: {len(rows)}")
print(f"First timestamp: {rows[0]['timestamp_utc']}")
print(f"Last  timestamp: {rows[-1]['timestamp_utc']}")
print("Headers:", list(rows[0].keys()))
notes = collections.Counter(r["notes"] for r in rows)
print("Top notes:", notes.most_common(15))
status = collections.Counter(r["sensor_status"] for r in rows)
print("Status:", dict(status))
uvs = [float(r["uv_index"]) for r in rows]
print(f"UV: min={min(uvs):.2f}, max={max(uvs):.2f}, mean={statistics.mean(uvs):.3f}")
temps = [float(r["device_temperature_c"]) for r in rows]
print(f"Temp: min={min(temps):.1f}, max={max(temps):.1f}, mean={statistics.mean(temps):.2f}")
