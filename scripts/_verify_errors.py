"""Quick verification of injected sensor errors in the CSV."""
import csv
from collections import Counter

rows = list(csv.DictReader(open("data/logs/wearable_uv_sensor_feed.csv", encoding="utf-8")))
print(f"Total rows: {len(rows)}")

# Empty / missing values
uv_empty = sum(1 for r in rows if r["uv_index"] == "")
temp_empty = sum(1 for r in rows if r["device_temperature_c"] == "")
rh_empty = sum(1 for r in rows if r["relative_humidity_pct"] == "")
print(f"Missing UV: {uv_empty}, Missing temp: {temp_empty}, Missing RH: {rh_empty}")

# Extreme temps (DHT12 spikes)
temp_spikes = [r for r in rows if r["device_temperature_c"] in ("-40.0", "80.0", "127.0")]
print(f"Temperature spikes (DHT12 errors): {len(temp_spikes)}")
for r in temp_spikes[:5]:
    print(f"  {r['timestamp_utc']}  temp={r['device_temperature_c']}")

# UV readings above 7 (spikes)
uv_high = [r for r in rows if r["uv_index"] != "" and float(r["uv_index"]) > 7]
print(f"UV readings > 7.0 (ADC spikes): {len(uv_high)}")
for r in uv_high[:5]:
    print(f"  {r['timestamp_utc']}  uv={r['uv_index']}")

# UV zero during peak daytime
uv_zero_day = [r for r in rows if r["uv_index"] == "0.00" and 9 <= int(r["timestamp_utc"][11:13]) <= 15]
print(f"UV=0.00 during 09-15h (dropouts): {len(uv_zero_day)}")

# Humidity saturation
rh_sat = sum(1 for r in rows if r["relative_humidity_pct"] == "99.9")
print(f"Humidity saturated at 99.9: {rh_sat}")

# Duplicate timestamps
ts_counts = Counter(r["timestamp_utc"] for r in rows)
dups = {ts: c for ts, c in ts_counts.items() if c > 1}
print(f"Duplicate timestamps: {len(dups)} unique ts, {sum(c-1 for c in dups.values())} extra rows")

# Timestamp jitter
jittered = sum(1 for r in rows if int(r["timestamp_utc"][17:19]) % 10 != 0)
print(f"Timestamp jitter (off 10s boundary): {jittered}")

# Stuck UV blocks (5+ identical consecutive values)
stuck_blocks = 0
run_len = 1
for i in range(1, len(rows)):
    if rows[i]["uv_index"] != "" and rows[i-1]["uv_index"] != "" \
       and rows[i]["uv_index"] == rows[i-1]["uv_index"]:
        run_len += 1
    else:
        if run_len >= 5:
            stuck_blocks += 1
        run_len = 1
print(f"UV stuck blocks (>=5 identical consecutive): {stuck_blocks}")

# Overall stats
valid_uv = [float(r["uv_index"]) for r in rows if r["uv_index"] != ""]
valid_temp = [float(r["device_temperature_c"]) for r in rows if r["device_temperature_c"] != "" and r["device_temperature_c"] not in ("-40.0", "80.0", "127.0")]
print(f"\nValid UV readings: {len(valid_uv)}, range [{min(valid_uv):.2f}, {max(valid_uv):.2f}], mean={sum(valid_uv)/len(valid_uv):.3f}")
print(f"Valid temp readings: {len(valid_temp)}, range [{min(valid_temp):.1f}, {max(valid_temp):.1f}], mean={sum(valid_temp)/len(valid_temp):.2f}")
