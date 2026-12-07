import os
import ssl
import random
import pandas as pd
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

# Load Neon credentials from .env
load_dotenv()

DB_URL = (
    f"postgresql+pg8000://{os.getenv('PGUSER')}:{os.getenv('PGPASSWORD')}"
    f"@{os.getenv('PGHOST')}/{os.getenv('PGDATABASE')}"
)

def get_engine():
    ssl_context = ssl.create_default_context()
    return create_engine(DB_URL, connect_args={"ssl_context": ssl_context})

def seed_ppa_contracts(conn):
    ppa_rows = [
        {
            "contract_id": "PPA-NO-HYDRO-01",
            "counterparty_name": "Statkraft Cross-Border Supply",
            "energy_source": "Hydro",
            "delivery_country": "GB",
            "contracted_mw": 120.00,
            "strike_price_gbp": 68.50,
            "valid_from": "2024-01-01",
            "valid_to": "2028-12-31",
        },
        {
            "contract_id": "PPA-UK-WIND-02",
            "counterparty_name": "Dogger Bank Offshore Wind Ltd",
            "energy_source": "Wind",
            "delivery_country": "GB",
            "contracted_mw": 85.00,
            "strike_price_gbp": 74.00,
            "valid_from": "2024-01-01",
            "valid_to": "2027-12-31",
        },
        {
            "contract_id": "PPA-UK-SOLAR-03",
            "counterparty_name": "Thames Valley Solar Partners",
            "energy_source": "Solar",
            "delivery_country": "GB",
            "contracted_mw": 40.00,
            "strike_price_gbp": 62.00,
            "valid_from": "2024-01-01",
            "valid_to": "2027-06-30",
        },
        {
            "contract_id": "PPA-UK-GAS-04",
            "counterparty_name": "Humber Flexible Generation",
            "energy_source": "Gas",
            "delivery_country": "GB",
            "contracted_mw": 55.00,
            "strike_price_gbp": 92.00,
            "valid_from": "2024-01-01",
            "valid_to": "2026-12-31",
        },
    ]

    upsert_ppa_sql = text("""
        INSERT INTO underpins_internal.ppa_contracts (
            contract_id, counterparty_name, energy_source, delivery_country,
            contracted_mw, strike_price_gbp, valid_from, valid_to
        )
        VALUES (
            :contract_id, :counterparty_name, :energy_source, :delivery_country,
            :contracted_mw, :strike_price_gbp, :valid_from, :valid_to
        )
        ON CONFLICT (contract_id) DO UPDATE SET
            contracted_mw = EXCLUDED.contracted_mw,
            strike_price_gbp = EXCLUDED.strike_price_gbp,
            valid_to = EXCLUDED.valid_to;
    """)
    conn.execute(upsert_ppa_sql, ppa_rows)
    print(f"Upserted {len(ppa_rows)} PPA hedge contracts into underpins_internal.ppa_contracts.")

def generate_customer_demand(conn):
    # Fetch existing timestamps from warehouse.dim_timestamp so joins align 100%
    ts_df = pd.read_sql(
        "SELECT ts_utc FROM warehouse.dim_timestamp ORDER BY ts_utc;",
        conn
    )

    if ts_df.empty:
        print("No timestamps found in warehouse.dim_timestamp. Run grid ingestion first.")
        return

    # Deterministic seed so portfolio numbers are reproducible
    rng = random.Random(42)

    segments = [
        {"name": "Data Centers", "base_mw": 140.0, "peak_mult": 1.08, "wknd_mult": 0.98, "tariff": 118.00},
        {"name": "Heavy Manufacturing", "base_mw": 95.0, "peak_mult": 1.35, "wknd_mult": 0.65, "tariff": 105.50},
        {"name": "Commercial Logistics", "base_mw": 55.0, "peak_mult": 1.40, "wknd_mult": 0.75, "tariff": 112.00},
    ]

    records = []
    for ts in pd.to_datetime(ts_df["ts_utc"], utc=True):
        hour = ts.hour
        is_weekend = ts.weekday() >= 5
        is_peak_hours = 7 <= hour <= 20

        for seg in segments:
            load = seg["base_mw"]
            if is_weekend:
                load *= seg["wknd_mult"]
            elif is_peak_hours:
                load *= seg["peak_mult"]

            # Scheduled day-ahead forecast vs actual metered load (+/- 4% variance)
            scheduled_mw = round(load * rng.uniform(0.98, 1.02), 2)
            actual_mw = round(scheduled_mw * rng.uniform(0.96, 1.04), 2)

            records.append(
                f"('{ts.isoformat()}', '{seg['name']}', {scheduled_mw}, {actual_mw}, {seg['tariff']})"
            )

    # Single-packet multi-row bulk upsert in chunks of 5,000 rows
    chunk_size = 5000
    for i in range(0, len(records), chunk_size):
        chunk = records[i : i + chunk_size]
        bulk_sql = text(f"""
            INSERT INTO underpins_internal.customer_demand_profile (
                ts_utc, client_segment, scheduled_load_mw, actual_load_mw, retail_tariff_gbp
            )
            VALUES {", ".join(chunk)}
            ON CONFLICT (ts_utc, client_segment) DO UPDATE SET
                scheduled_load_mw = EXCLUDED.scheduled_load_mw,
                actual_load_mw = EXCLUDED.actual_load_mw,
                retail_tariff_gbp = EXCLUDED.retail_tariff_gbp;
        """)
        conn.execute(bulk_sql)

    print(f"Upserted {len(records):,} customer load rows across {len(ts_df):,} timestamps.")

def main():
    engine = get_engine()
    with engine.begin() as conn:
        seed_ppa_contracts(conn)
        generate_customer_demand(conn)

if __name__ == "__main__":
    main()
