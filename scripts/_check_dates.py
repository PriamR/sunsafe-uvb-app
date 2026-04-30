"""Check date ranges of the API data files used by the notebook"""
import csv

for fname, ts_col in [
    (r"data/logs/hourly_weather_uv_log.csv", "timestamp"),
    (r"data/logs/hourly_risk_vitd_estimates.csv", "timestamp"),
    (r"data/logs/daily_weather_uv_log.csv", "date"),
]:
    with open(fname, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    ts_vals = [r.get(ts_col, "") for r in rows if r.get(ts_col, "")]
    uv_vals = []
    for r in rows:
        for k in r:
            if "uv" in k.lower() and r[k].strip() not in ("", "0", "0.0"):
                try:
                    uv_vals.append(float(r[k]))
                except ValueError:
                    pass
                break
    print(f"\n{fname.split('/')[-1]}:")
    print(f"  Rows: {len(rows)}, first={ts_vals[0] if ts_vals else 'N/A'}, last={ts_vals[-1] if ts_vals else 'N/A'}")
    print(f"  Non-zero UV readings: {len(uv_vals)}, max={max(uv_vals) if uv_vals else 'N/A'}")
