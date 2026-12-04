-- 1. Create Data Warehouse Layers
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS warehouse;
CREATE SCHEMA IF NOT EXISTS marts;

-- 2. Shared Dimension Tables
CREATE TABLE IF NOT EXISTS warehouse.dim_date (
    date_id SERIAL PRIMARY KEY,
    year INT NOT NULL,
    quarter INT NOT NULL CHECK (quarter BETWEEN 1 AND 4),
    month INT NOT NULL CHECK (month BETWEEN 1 AND 12),
    year_month VARCHAR(7) NOT NULL UNIQUE       -- e.g., '2024-01'
);

CREATE TABLE IF NOT EXISTS warehouse.dim_country (
    country_id SERIAL PRIMARY KEY,
    country_code VARCHAR(2) NOT NULL UNIQUE,    -- 'NO' or 'GB'
    country_name VARCHAR(50) NOT NULL,
    currency_code VARCHAR(3) NOT NULL           -- 'NOK' or 'GBP'
);

CREATE TABLE IF NOT EXISTS warehouse.dim_commodity (
    commodity_id SERIAL PRIMARY KEY,
    commodity_code VARCHAR(20) NOT NULL UNIQUE, -- SITC code (e.g., '33', '34', '35') or fuel code
    commodity_name VARCHAR(150) NOT NULL,       -- e.g., 'Petroleum', 'Natural Gas', 'Electricity - Hydro'
    category VARCHAR(50) NOT NULL               -- 'Fossil Fuel' or 'Electricity'
);

-- 3. Warehouse Fact Tables (Mapped to SSB & UK DESNZ/National Data Library)
-- SSB Table 08806: External Trade in Goods
CREATE TABLE IF NOT EXISTS warehouse.fact_external_trade (
    trade_id SERIAL PRIMARY KEY,
    date_id INT NOT NULL REFERENCES warehouse.dim_date(date_id),
    reporter_country_id INT NOT NULL REFERENCES warehouse.dim_country(country_id),
    partner_country_id INT NOT NULL REFERENCES warehouse.dim_country(country_id),
    commodity_id INT NOT NULL REFERENCES warehouse.dim_commodity(commodity_id),
    flow_direction VARCHAR(10) NOT NULL,        -- 'EXPORT' or 'IMPORT'
    trade_value_nok NUMERIC(16, 2),
    net_weight_tonnes NUMERIC(14, 2),
    source_table VARCHAR(50) DEFAULT 'SSB_08806'
);

-- SSB Table 11561 & UK ECUK: Electricity Generation & Energy Flow
CREATE TABLE IF NOT EXISTS warehouse.fact_energy_balance (
    balance_id SERIAL PRIMARY KEY,
    date_id INT NOT NULL REFERENCES warehouse.dim_date(date_id),
    country_id INT NOT NULL REFERENCES warehouse.dim_country(country_id),
    commodity_id INT NOT NULL REFERENCES warehouse.dim_commodity(commodity_id),
    metric_type VARCHAR(50) NOT NULL,           -- 'GENERATION', 'CONSUMPTION', 'IMPORT', 'EXPORT'
    sector VARCHAR(50) DEFAULT 'ALL',           -- 'ALL', 'DOMESTIC', 'INDUSTRIAL'
    volume_mwh NUMERIC(14, 2) NOT NULL,         -- Standardized to Megawatt-hours (MWh)
    source_table VARCHAR(50) NOT NULL           -- 'SSB_11561' or 'UK_ECUK'
);

-- UK Quarterly Domestic and Industrial Energy Prices
CREATE TABLE IF NOT EXISTS warehouse.fact_uk_energy_prices (
    price_id SERIAL PRIMARY KEY,
    date_id INT NOT NULL REFERENCES warehouse.dim_date(date_id),
    commodity_id INT NOT NULL REFERENCES warehouse.dim_commodity(commodity_id),
    sector VARCHAR(30) NOT NULL,                -- 'DOMESTIC' or 'INDUSTRIAL'
    price_index_value NUMERIC(10, 2) NOT NULL,
    unit_price_pence_kwh NUMERIC(10, 4),
    source_table VARCHAR(50) DEFAULT 'UK_ENERGY_PRICES'
);
