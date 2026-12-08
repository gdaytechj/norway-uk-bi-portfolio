import os
import ssl
import requests
import pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()
ssl_context = ssl.create_default_context()
db_url = (
    f"postgresql+pg8000://{os.getenv('PGUSER')}:{os.getenv('PGPASSWORD')}"
    f"@{os.getenv('PGHOST')}:5432/{os.getenv('PGDATABASE')}"
)
engine = create_engine(db_url, connect_args={"ssl_context": ssl_context})

base_url = (
    "https:" + chr(47)*2 + "data.elexon.co.uk" + chr(47) + "bmrs" + chr(47)
    + "api" + chr(47) + "v1" + chr(47) + "balancing" + chr(47) + "settlement" + chr(47) + "system-prices"
)

def fetch_day(day_date):
    url = f"{base_url}{chr(47)}{day_date.isoformat()}"
    day_rows = []
    try:
        resp = requests.get(url, params={"format": "json"}, timeout=30)
        if resp.status_code == 200:
            payload = resp.json()
            items = payload if isinstance(payload, list) else payload.get("data", [])
            for item in items:
                if item.get("startTime") and item.get("systemSellPrice") is not None:
                    ts = pd.to_datetime(item["startTime"], utc=True)
                    day_rows.append({
                        "ts_utc": ts.isoformat(),
                        "price_gbp": round(float(item["systemSellPrice"]), 2),
                    })
    except Exception:
        pass
    return day_rows

end_utc = datetime.now(timezone.utc).date()
start_utc = end_utc - timedelta(days=1460)
all_dates = [start_utc + timedelta(days=i) for i in range((end_utc - start_utc).days + 1)]

print(f"Fetching {len(all_dates)} days of UK wholesale system prices in parallel...")

rows = []
with ThreadPoolExecutor(max_workers=10) as pool:
    futures = [pool.submit(fetch_day, d) for d in all_dates]
    for idx, f in enumerate(as_completed(futures), 1):
        rows.extend(f.result())
        if idx % 250 == 0 or idx == len(all_dates):
            print(f"  Completed {idx}/{len(all_dates)} days ({len(rows):,} price slots collected)...")

df = pd.DataFrame(rows).drop_duplicates(subset=["ts_utc"])
print(f"Total unique half-hourly UK wholesale prices collected: {len(df):,}")

if not df.empty:
    batch_size = 5000
    with engine.begin() as conn:
        for i in range(0, len(df), batch_size):
            chunk = df.iloc[i:i + batch_size]
            vals = ",".join(f"('{r.ts_utc}'::timestamptz, {r.price_gbp})" for r in chunk.itertuples())
            conn.execute(text(f"""
                UPDATE warehouse.fact_interconnector_market AS f
                SET gb_system_price_gbp = v.price_gbp,
                    ingested_at = CURRENT_TIMESTAMP
                FROM (VALUES {vals}) AS v(ts_utc, price_gbp)
                WHERE f.ts_utc = v.ts_utc AND f.interconnector_code = 'NSL'
            """))
            print(f"  Updated price batch {i + len(chunk):,} / {len(df):,}...")

print("Successfully backfilled gb_system_price_gbp in Neon!")
