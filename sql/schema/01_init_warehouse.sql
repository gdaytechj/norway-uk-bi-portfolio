-- 1. Reset empty starter tables and ensure Data Warehouse layers exist
DROP TABLE IF EXISTS warehouse.fact_uk_energy_prices CASCADE;
DROP TABLE IF EXISTS warehouse.fact_energy_balance CASCADE;
DROP TABLE IF EXISTS warehouse.fact_external_trade CASCADE;
DROP TABLE IF EXISTS warehouse.dim_commodity CASCADE;
DROP TABLE IF EXISTS warehouse.dim_country CASCADE;
DROP TABLE IF EXISTS warehouse.dim_date CASCADE;

CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS warehouse;
CREATE SCHEMA IF NOT EXISTS marts;

-- 2. Dimension Tables (High-Frequency UTC Telemetry)
CREATE TABLE warehouse.dim_timestamp (
    ts_utc TIMESTAMPTZ PRIMARY KEY,
    date_utc DATE NOT NULL,
    year INT NOT NULL,
    month INT NOT NULL,
    day_of_week VARCHAR(10) NOT NULL,
    hour_utc INT NOT NULL CHECK (hour_utc BETWEEN 0 AND 23),
    settlement_period INT CHECK (settlement_period BETWEEN 1 AND 50)
);

CREATE TABLE warehouse.dim_country (
    country_id SERIAL PRIMARY KEY,
    country_code VARCHAR(5) NOT NULL UNIQUE,    -- e.g., 'GB', 'NO', 'NO2' (Southern Norway)
    country_name VARCHAR(50) NOT NULL,
    currency_code VARCHAR(3) NOT NULL
);

CREATE TABLE warehouse.dim_fuel_type (
    fuel_id SERIAL PRIMARY KEY,
    fuel_code VARCHAR(30) NOT NULL UNIQUE,      -- e.g., 'WIND', 'HYDRO', 'GAS', 'NUCLEAR', 'SOLAR', 'NSL_IMPORT'
    fuel_name VARCHAR(100) NOT NULL,
    is_renewable BOOLEAN NOT NULL
);

-- 3. Fact Tables (250k+ Row Scale, Upsert-Safe)
-- Half-hourly / Hourly Generation & Demand (UK NESO/Elexon & Norway NVE)
CREATE TABLE warehouse.fact_grid_generation (
    gen_id BIGSERIAL PRIMARY KEY,
    ts_utc TIMESTAMPTZ NOT NULL REFERENCES warehouse.dim_timestamp(ts_utc),
    country_id INT NOT NULL REFERENCES warehouse.dim_country(country_id),
    fuel_id INT NOT NULL REFERENCES warehouse.dim_fuel_type(fuel_id),
    generation_mw NUMERIC(12, 2) NOT NULL,      -- Megawatts (MW)
    share_pct NUMERIC(6, 2),                    -- % of national generation mix
    source_api VARCHAR(50) NOT NULL,            -- e.g., 'UK_NESO_API', 'NO_NVE_API'
    ingested_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (ts_utc, country_id, fuel_id)
);

-- Cross-Border North Sea Link Flows & Wholesale Prices (NO2 <-> GB)
CREATE TABLE warehouse.fact_interconnector_market (
    market_id BIGSERIAL PRIMARY KEY,
    ts_utc TIMESTAMPTZ NOT NULL REFERENCES warehouse.dim_timestamp(ts_utc),
    interconnector_code VARCHAR(20) NOT NULL,   -- 'NSL' (North Sea Link)
    flow_mw NUMERIC(12, 2) NOT NULL,            -- Positive = Import to GB from NO, Negative = Export to NO
    gb_system_price_gbp NUMERIC(10, 2),         -- UK Wholesale System Sell/Buy Price (£/MWh)
    no2_spot_price_eur NUMERIC(10, 2),          -- Southern Norway (NO2) Bidding Zone Price (€/MWh)
    source_api VARCHAR(50) NOT NULL,
    ingested_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (ts_utc, interconnector_code)
);
