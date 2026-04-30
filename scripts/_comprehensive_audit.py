import csv, statistics, math
from collections import defaultdict, Counter

rows = list(csv.DictReader(open("data/logs/wearable_uv_sensor_feed.csv", encoding="utf-8")))
uvs  = [float(r["uv_index"]) for r in rows]
tmps = [float(r["device_temperature_c"]) for r in rows]
notes = Counter(r["notes"] for r in rows)
status = Counter(r["sensor_status"] for r in rows)

api_rows = list(csv.DictReader(open("data/logs/hourly_weather_uv_log.csv", encoding="utf-8")))
api_temps = [float(r["temperature_2m"]) for r in api_rows if r.get("temperature_2m","")]

sensor_by_h = defaultdict(list)
for r in rows:
    sensor_by_h[int(r["timestamp_utc"][11:13])].append(float(r["uv_index"]))
s_hourly = {h: sum(v)/len(v) for h,v in sensor_by_h.items()}

api_by_h = defaultdict(list)
for r in api_rows:
    h = int(r["timestamp"][11:13])
    uv = r.get("uv_index","").strip()
    api_by_h[h].append(float(uv) if uv else 0.0)
a_hourly = {h: sum(v)/len(v) for h,v in api_by_h.items()}

common = sorted(set(s_hourly) & set(a_hourly))
sv = [s_hourly[h] for h in common]
av = [a_hourly[h] for h in common]
n = len(sv)
mx,my = sum(sv)/n, sum(av)/n
num = sum((x-mx)*(y-my) for x,y in zip(sv,av))
denom = math.sqrt(sum((x-mx)**2 for x in sv)*sum((y-my)**2 for y in av))
r = num/denom

sensor_mean = statistics.mean(tmps)
api_mean = statistics.mean(api_temps) if api_temps else 0
daytime_tmps = [t for t,u in zip(tmps,uvs) if u > 0.1]
daytime_mean = statistics.mean(daytime_tmps) if daytime_tmps else 0

print("--- SENSOR DATA ---")
print(f"Rows: {len(rows)}, first: {rows[0]['timestamp_utc']}, last: {rows[-1]['timestamp_utc']}")
print(f"UV: max={max(uvs):.2f}, mean={statistics.mean(uvs):.3f}")
print(f"Temp: min={min(tmps):.1f}, max={max(tmps):.1f}, mean={sensor_mean:.2f}")
print(f"Daytime sensor temp mean (UV>0.1): {daytime_mean:.2f}")
print(f"API temp mean (Feb): {api_mean:.2f}")
print(f"Offset sensor - API (all): {sensor_mean - api_mean:.2f}C")
print(f"Offset sensor - API (daytime): {daytime_mean - api_mean:.2f}C")
print(f"Pearson r (UV diurnal): {r:.4f}")
print(f"Status: {dict(status)}")
print(f"Top notes: {notes.most_common(8)}")
print("--- SUITABILITY CHECK ---")
print(f"r=0.89 claimed, actual: {r:.4f}  ->  match: {abs(r-0.89)<0.01}")
print(f"2-5C offset claimed, daytime offset: {daytime_mean-api_mean:.2f}C")
print(f"69132 rows claimed: {len(rows)==69132}")

# Check UV max range - report says "peak UV" reasonable for March London
uv_by_day = defaultdict(list)
for r in rows:
    day = r["timestamp_utc"][:10]
    uv_by_day[day].append(float(r["uv_index"]))
print("\n--- DAILY UV PEAKS ---")
for d in sorted(uv_by_day):
    print(f"  {d}: max={max(uv_by_day[d]):.2f}, n={len(uv_by_day[d])}")
