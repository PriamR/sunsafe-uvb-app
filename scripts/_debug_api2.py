"""Check both historical API CSVs for UV data"""
import csv

for path in [
    r"data/logs/historical_hourly_openmeteo.csv",
    r"data/logs/historical_hourly_openmeteo_v2.csv",
]:
    try:
        with open(path, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            cols = reader.fieldnames
            rows = list(reader)
        print(f"\n=== {path} ===")
        print(f"Columns: {cols}")
        print(f"Rows: {len(rows)}")

        # Find rows with non-empty uv_index
        uv_col = None
        for c in cols:
            if "uv" in c.lower():
                uv_col = c
                break
        if uv_col:
            nonempty = [(r["timestamp"] if "timestamp" in r else list(r.values())[4],
                         r[uv_col])
                        for r in rows if r.get(uv_col,"").strip() not in ("", "0", "0.0")]
            print(f"Non-zero UV rows (using '{uv_col}'): {len(nonempty)}")
            print("Sample:", nonempty[:10])
        else:
            print("No UV column found")

        # Show sample including shortwave / direct_radiation
        rad_cols = [c for c in cols if "rad" in c.lower() or "short" in c.lower()]
        if rad_cols:
            nonempty_rad = [(r["timestamp"] if "timestamp" in r else list(r.values())[4],
                             {c: r[c] for c in rad_cols})
                            for r in rows if any(r.get(c,"").strip() not in ("","0","0.0") for c in rad_cols)]
            print(f"Non-zero radiation rows: {len(nonempty_rad)}")
            print("Sample:", nonempty_rad[:5])
    except FileNotFoundError:
        print(f"\n{path}: FILE NOT FOUND")
