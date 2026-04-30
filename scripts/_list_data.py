"""List all CSV files and their key columns"""
import csv, os

data_dir = r"data/logs"
for fname in sorted(os.listdir(data_dir)):
    if not fname.endswith(".csv"):
        continue
    path = os.path.join(data_dir, fname)
    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames
        first = next(reader, None)
    size = os.path.getsize(path)
    print(f"\n{fname}  ({size//1024}KB)")
    print(f"  Columns: {cols}")
    if first:
        print(f"  First row: {dict(list(first.items())[:5])}")
