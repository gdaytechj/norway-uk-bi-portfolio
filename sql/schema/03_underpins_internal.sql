-- 1. Create isolated schema for Underpins' internal ETRM / ERP data
CREATE SCHEMA IF NOT EXISTS underpins_internal;

-- 2. PPA Hedge Contracts (Supply side: locked-in wholesale purchase agreements)
CREATE TABLE IF NOT EXISTS underpins_internal.ppa_contracts (
    contract_id VARCHAR(20) PRIMARY KEY,
    counterparty_name VARCHAR(100) NOT NULL,
    energy_source VARCHAR(30) NOT NULL,
    delivery_country VARCHAR(5) NOT NULL DEFAULT 'GB',
    contracted_mw NUMERIC(10, 2) NOT NULL,
    strike_price_gbp NUMERIC(10, 2) NOT NULL,
    valid_from DATE NOT NULL,
    valid_to DATE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 3. Industrial Customer Load Profiles (Demand side: half-hourly retail obligations)
CREATE TABLE IF NOT EXISTS underpins_internal.customer_demand_profile (
    demand_id SERIAL PRIMARY KEY,
    timestamp_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    client_segment VARCHAR(50) NOT NULL,
    scheduled_load_mw NUMERIC(10, 2) NOT NULL,
    actual_load_mw NUMERIC(10, 2) NOT NULL,
    retail_tariff_gbp NUMERIC(10, 2) NOT NULL,
    UNIQUE (timestamp_utc, client_segment)
);

-- Index for fast joins against warehouse.dim_timestamp
CREATE INDEX IF NOT EXISTS idx_customer_demand_ts 
    ON underpins_internal.customer_demand_profile (timestamp_utc);
