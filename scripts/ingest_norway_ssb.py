import os
import ssl
import calendar
import requests
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()
ssl_context = ssl.create_default_context()
db_url = (
    f"postgresql+pg8000://{os.getenv('PGUSER')}:{os.getenv('PGPASSWORD')}"
    f"@{os.getenv('PGHOST')}:5432/{os.getenv('PGDATABASE')}"
)
engine = create_engine(db_url, connect_args={"ssl_context": ssl_context})

# 1. Query SSB PxWeb REST API (Table 12824: Norwegian Electricity Generation by Source)
s = chr(47)
api_url = "https:" + s*2 + "data.ssb.no" + s + "api" + s + "v0" + s + "en" + s + "table" + s + "12824"

query_payload = {
    "query": [
        {"code": "Produk2", "selection": {"filter": "item", "values": ["01.01", "01.02", "01.03"]}},
        {"code": "ContentsCode", "selection": {"filter": "item", "values": ["Kraft"]}},
        {"code": "Tid", "selection": {"filter": "top", "values": ["120"]}}  # Last 10 years (120 months)
    ],
    "response": {"format": "json-stat2"}
}

print("Fetching live Norwegian electricity generation (Hydro, Wind, Thermal) from SSB API...")
resp = requests.post(api_url, json=query_payload, timeout=30)
resp.raise_for_status()
data = resp.json()

# 2. Parse JSON-stat2 cube into clean tabular rows
prod_index = data["dimension"]["Produk2"]["category"]["index"]
tid_index = data["dimension"]["Tid"]["category"]["index"]
prod_codes = sorted(prod_index.keys(), key=lambda k: prod_index[k])
tid_codes = sorted(tid_index.keys(), key=lambda k: tid_index[k])
values = data["value"]

FUEL_MAP = {"01.01": "HYDRO", "01.02": "OTHER", "01.03": "WIND"}

rows = []
idx = 0
for p_code in prod_codes:
    for t_code in tid_codes:
        gwh_val = values[idx]
        idx += 1
        if gwh_val is None:
            continue
        year = int(t_code[:4])
        month = int(t_code[5:7])
        hours_in_month = calendar.monthrange(year, month)[1] * 24
        # Convert monthly GWh -> average MW capacity output for apples-to-apples comparison with UK MW
        avg_mw = round((float(gwh_val) * 1000.0) / hours_in_month, 2)
        ts = pd.Timestamp(year=year, month=month, day=1, hour=0, tz="UTC")
        rows.append({
            "ts_utc": ts.isoformat(),
            "date_utc": str(ts.date()),
            "year": year,
            "month": month,
            "day_of_week": ts.strftime("%A"),
            "hour_utc": 0,
            "settlement_period": 1,
            "fuel_code": FUEL_MAP[p_code],
            "generation_mw": avg_mw,
        })

df = pd.DataFrame(rows)
# Compute monthly generation share %
totals = df.groupby("ts_utc")["generation_mw"].transform("sum")
df["share_pct"] = ((df["generation_mw"] / totals) * 100).round(2)
print(f"Parsed {len(df)} Norwegian monthly generation rows across {df['ts_utc'].nunique()} months.")

# 3. Single-packet bulk upsert into Neon Data Warehouse
with engine.begin() as conn:
    no_id = conn.execute(text("SELECT country_id FROM warehouse.dim_country WHERE country_code = 'NO'")).scalar()
    fuel_lookup = dict(conn.execute(text("SELECT fuel_code, fuel_id FROM warehouse.dim_fuel_type")).fetchall())

    ts_df = df[["ts_utc", "date_utc", "year", "month", "day_of_week", "hour_utc", "settlement_period"]].drop_duplicates()
    ts_vals = ",".join(
        f"('{r.ts_utc}','{r.date_utc}',{r.year},{r.month},'{r.day_of_week}',{r.hour_utc},{r.settlement_period})"
        for r in ts_df.itertuples()
    )
    conn.execute(text(f"""
        INSERT INTO warehouse.dim_timestamp (ts_utc, date_utc, year, month, day_of_week, hour_utc, settlement_period)
        VALUES {ts_vals} ON CONFLICT (ts_utc) DO NOTHING
    """))

    gen_vals = ",".join(
        f"('{r.ts_utc}',{no_id},{fuel_lookup[r.fuel_code]},{r.generation_mw},{r.share_pct},'NO_SSB_12824_API')"
        for r in df.itertuples()
    )
    conn.execute(text(f"""
        INSERT INTO warehouse.fact_grid_generation (ts_utc, country_id, fuel_id, generation_mw, share_pct, source_api)
        VALUES {gen_vals}
        ON CONFLICT (ts_utc, country_id, fuel_id)
        DO UPDATE SET generation_mw = EXCLUDED.generation_mw, share_pct = EXCLUDED.share_pct, ingested_at = CURRENT_TIMESTAMP
    """))

print("Successfully bulk-upserted Norwegian generation data into Neon!")
