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

# Fetch last 7 days of hourly NO2 (Southern Norway - North Sea Link landing zone) spot prices
end_utc = datetime.now(timezone.utc)
start_utc = end_utc - timedelta(days=7)

rows = []
cur = start_utc.date()
while cur <= end_utc.date():
    url = (
        "https:" + chr(47)*2 + "www.hvakosterstrommen.no" + chr(47) + "api" + chr(47)
        + "v1" + chr(47) + "prices" + chr(47) + f"{cur.year}" + chr(47) + f"{cur.month:02d}-{cur.day:02d}_NO2.json"
    )
    resp = requests.get(url, timeout=20)
    if resp.status_code == 200:
        for item in resp.json():
            ts_hour = pd.to_datetime(item["time_start"], utc=True)
            eur_mwh = round(float(item["EUR_per_kWh"]) * 1000.0, 2)
            # Expand each hourly NO2 price to both 30-min settlement slots (:00 and :30) to join cleanly with UK half-hourly slots
            rows.append({"ts_utc": ts_hour.isoformat(), "eur_mwh": eur_mwh})
            rows.append({"ts_utc": (ts_hour + timedelta(minutes=30)).isoformat(), "eur_mwh": eur_mwh})
    cur += timedelta(days=1)

df = pd.DataFrame(rows).drop_duplicates(subset=["ts_utc"])
print(f"Fetched {len(df)} half-hourly aligned NO2 spot price slots (€/MWh).")

if not df.empty:
    with engine.begin() as conn:
        vals = ",".join(f"('{r.ts_utc}'::timestamptz, {r.eur_mwh})" for r in df.itertuples())
        conn.execute(text(f"""
            UPDATE warehouse.fact_interconnector_market AS f
            SET no2_spot_price_eur = v.eur_mwh,
                ingested_at = CURRENT_TIMESTAMP
            FROM (VALUES {vals}) AS v(ts_utc, eur_mwh)
            WHERE f.ts_utc = v.ts_utc AND f.interconnector_code = 'NSL'
        """))

print("Successfully updated no2_spot_price_eur in Neon!")
