import os
import ssl
import time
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

base_url = "https:" + chr(47)*2 + "data.elexon.co.uk" + chr(47) + "bmrs" + chr(47) + "api" + chr(47) + "v1" + chr(47) + "generation" + chr(47) + "outturn" + chr(47) + "summary"

FUEL_MAP = {
    "WIND": "WIND", "NPSHYD": "HYDRO", "PS": "HYDRO",
    "NUCLEAR": "NUCLEAR", "CCGT": "GAS", "OCGT": "GAS",
    "BIOMASS": "BIOMASS", "COAL": "COAL", "SOLAR": "SOLAR",
}

with engine.begin() as conn:
    gb_id = conn.execute(text("SELECT country_id FROM warehouse.dim_country WHERE country_code = 'GB'")).scalar()
    fuel_lookup = dict(conn.execute(text("SELECT fuel_code, fuel_id FROM warehouse.dim_fuel_type")).fetchall())

end_overall = datetime.now(timezone.utc)
total_days = 1460  # 4 years (~250,000+ generation rows)
chunk_days = 30

total_gen_inserted = 0
total_nsl_inserted = 0

print(f"Starting 4 year historical backfill ({total_days} days in {chunk_days}-day chunks)...")

for offset in range(0, total_days, chunk_days):
    chunk_end = end_overall - timedelta(days=offset)
    chunk_start = max(end_overall - timedelta(days=offset + chunk_days), end_overall - timedelta(days=total_days))

    params = {
        "startTime": chunk_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endTime": chunk_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "format": "json",
    }

    print(f"\n[{chunk_start.date()} -> {chunk_end.date()}] Fetching Elexon BMRS...")
    resp = requests.get(base_url, params=params, timeout=60)
    resp.raise_for_status()
    payload = resp.json()
    records = payload if isinstance(payload, list) else payload.get("data", [])

    gen_rows, nsl_rows = [], []
    for slot in records:
        ts = pd.to_datetime(slot["startTime"], utc=True)
        sp = int(slot.get("settlementPeriod", (ts.hour * 2) + (1 if ts.minute < 30 else 2)))
        agg, total_mw = {}, 0.0

        for item in slot.get("data", []):
            ftype = item.get("fuelType", "")
            mw = float(item.get("generation", 0) or 0)
            if ftype == "INTNSL":
                nsl_rows.append({"ts_utc": ts.isoformat(), "flow_mw": round(mw, 2)})
            else:
                mapped = FUEL_MAP.get(ftype, "OTHER")
                agg[mapped] = agg.get(mapped, 0.0) + mw
                total_mw += max(mw, 0.0)

        for fuel_code, mw_val in agg.items():
            share = round((mw_val / total_mw) * 100, 2) if total_mw > 0 else 0.0
            gen_rows.append({
                "ts_utc": ts.isoformat(), "date_utc": str(ts.date()), "year": ts.year, "month": ts.month,
                "day_of_week": ts.strftime("%A"), "hour_utc": ts.hour, "settlement_period": sp,
                "fuel_code": fuel_code, "generation_mw": round(mw_val, 2), "share_pct": share,
            })

    if not gen_rows:
        print("  No rows returned for this window, skipping.")
        continue

    df_gen = pd.DataFrame(gen_rows).drop_duplicates(subset=["ts_utc", "fuel_code"])
    df_nsl = pd.DataFrame(nsl_rows).drop_duplicates(subset=["ts_utc"]) if nsl_rows else pd.DataFrame()

    with engine.begin() as conn:
        ts_df = df_gen[["ts_utc", "date_utc", "year", "month", "day_of_week", "hour_utc", "settlement_period"]].drop_duplicates()
        ts_vals = ",".join(
            f"('{r.ts_utc}','{r.date_utc}',{r.year},{r.month},'{r.day_of_week}',{r.hour_utc},{r.settlement_period})"
            for r in ts_df.itertuples()
        )
        conn.execute(text(f"""
            INSERT INTO warehouse.dim_timestamp (ts_utc, date_utc, year, month, day_of_week, hour_utc, settlement_period)
            VALUES {ts_vals} ON CONFLICT (ts_utc) DO NOTHING
        """))

        gen_vals = ",".join(
            f"('{r.ts_utc}',{gb_id},{fuel_lookup[r.fuel_code]},{r.generation_mw},{r.share_pct},'UK_ELEXON_BMRS')"
            for r in df_gen.itertuples()
        )
        conn.execute(text(f"""
            INSERT INTO warehouse.fact_grid_generation (ts_utc, country_id, fuel_id, generation_mw, share_pct, source_api)
            VALUES {gen_vals}
            ON CONFLICT (ts_utc, country_id, fuel_id)
            DO UPDATE SET generation_mw = EXCLUDED.generation_mw, share_pct = EXCLUDED.share_pct, ingested_at = CURRENT_TIMESTAMP
        """))

        if not df_nsl.empty:
            nsl_vals = ",".join(f"('{r.ts_utc}','NSL',{r.flow_mw},'UK_ELEXON_BMRS')" for r in df_nsl.itertuples())
            conn.execute(text(f"""
                INSERT INTO warehouse.fact_interconnector_market (ts_utc, interconnector_code, flow_mw, source_api)
                VALUES {nsl_vals}
                ON CONFLICT (ts_utc, interconnector_code)
                DO UPDATE SET flow_mw = EXCLUDED.flow_mw, ingested_at = CURRENT_TIMESTAMP
            """))

    total_gen_inserted += len(df_gen)
    total_nsl_inserted += len(df_nsl)
    print(f"  Upserted {len(df_gen)} gen rows & {len(df_nsl)} NSL rows (Running total: {total_gen_inserted:,} gen).")
    time.sleep(0.5)

print(f"\nBackfill complete! Total generation rows processed: {total_gen_inserted:,} | Total NSL rows: {total_nsl_inserted:,}")
