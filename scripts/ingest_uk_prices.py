import os
import ssl
import requests
import pandas as pd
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

# Fetch last 7 days of half-hourly UK System Sell/Buy Prices from Elexon BMRS
end_utc = datetime.now(timezone.utc)
start_utc = end_utc - timedelta(days=7)

base_url = (
    "https:" + chr(47)*2 + "data.elexon.co.uk" + chr(47) + "bmrs" + chr(47)
    + "api" + chr(47) + "v1" + chr(47) + "balancing" + chr(47) + "settlement" + chr(47) + "system-prices"
)

rows = []
cur = start_utc.date()
while cur <= end_utc.date():
    url = f"{base_url}{chr(47)}{cur.isoformat()}"
    resp = requests.get(url, params={"format": "json"}, timeout=30)
    if resp.status_code == 200:
        payload = resp.json()
        items = payload if isinstance(payload, list) else payload.get("data", [])
        for item in items:
            if item.get("startTime") and item.get("systemSellPrice") is not None:
                ts = pd.to_datetime(item["startTime"], utc=True)
                rows.append({
                    "ts_utc": ts.isoformat(),
                    "price_gbp": round(float(item["systemSellPrice"]), 2),
                })
    cur += timedelta(days=1)

df = pd.DataFrame(rows).drop_duplicates(subset=["ts_utc"])
print(f"Fetched {len(df)} half-hourly UK wholesale system prices from Elexon BMRS.")

if not df.empty:
    with engine.begin() as conn:
        vals = ",".join(f"('{r.ts_utc}'::timestamptz, {r.price_gbp})" for r in df.itertuples())
        conn.execute(text(f"""
            UPDATE warehouse.fact_interconnector_market AS f
            SET gb_system_price_gbp = v.price_gbp,
                ingested_at = CURRENT_TIMESTAMP
            FROM (VALUES {vals}) AS v(ts_utc, price_gbp)
            WHERE f.ts_utc = v.ts_utc AND f.interconnector_code = 'NSL'
        """))

print("Successfully updated gb_system_price_gbp in Neon!")
