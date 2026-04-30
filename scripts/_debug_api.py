"""Debug API CSV structure"""
import csv

api_path = r"data/logs/historical_hourly_openmeteo.csv"
with open(api_path, encoding="utf-8") as f:
    reader = csv.DictReader(f)
    print("Columns:", reader.fieldnames)
    rows = []
    for i, row in enumerate(reader):
        rows.append(row)
        if i < 5:
            print(row)

print(f"Total rows: {len(rows)}")
print("Last row:", rows[-1])
# Show range of timestamps
timestamps = [r.get("timestamp","") or r.get("time","") for r in rows[:5]]
print("Sample timestamps:", timestamps)
