-- ============================================================================
-- Underpins Energy & Trade Analytics: Analytical SQL Marts Views (marts schema)
-- ============================================================================

-- 1. UK Grid Generation Mix & Rolling 24h Volatility View
CREATE OR REPLACE VIEW marts.vw_uk_grid_rolling_metrics AS
WITH gb_slot_summary AS (
    SELECT
        t.ts_utc,
        t.date_utc,
        t.year,
        t.month,
        t.day_of_week,
        t.hour_utc,
        t.settlement_period,
        SUM(g.generation_mw) AS total_gb_generation_mw,
        SUM(CASE WHEN f.is_renewable THEN g.generation_mw ELSE 0 END) AS renewable_generation_mw,
        ROUND(
            (SUM(CASE WHEN f.is_renewable THEN g.generation_mw ELSE 0 END)
            / NULLIF(SUM(g.generation_mw), 0)) * 100, 2
        ) AS renewable_share_pct,
        SUM(CASE WHEN f.fuel_code = 'WIND' THEN g.generation_mw ELSE 0 END) AS wind_mw,
        SUM(CASE WHEN f.fuel_code = 'GAS' THEN g.generation_mw ELSE 0 END) AS gas_mw,
        SUM(CASE WHEN f.fuel_code = 'NUCLEAR' THEN g.generation_mw ELSE 0 END) AS nuclear_mw
    FROM warehouse.dim_timestamp t
    JOIN warehouse.fact_grid_generation g ON t.ts_utc = g.ts_utc
    JOIN warehouse.dim_country c ON g.country_id = c.country_id
    JOIN warehouse.dim_fuel_type f ON g.fuel_id = f.fuel_id
    WHERE c.country_code = 'GB'
    GROUP BY t.ts_utc, t.date_utc, t.year, t.month, t.day_of_week, t.hour_utc, t.settlement_period
)
SELECT
    s.*,
    m.flow_mw AS nsl_flow_mw,
    m.gb_system_price_gbp,
    ROUND(AVG(m.gb_system_price_gbp) OVER (
        ORDER BY s.ts_utc ROWS BETWEEN 47 PRECEDING AND CURRENT ROW
    ), 2) AS rolling_24h_avg_price_gbp,
    ROUND(STDDEV(m.gb_system_price_gbp) OVER (
        ORDER BY s.ts_utc ROWS BETWEEN 47 PRECEDING AND CURRENT ROW
    ), 2) AS rolling_24h_price_volatility_gbp,
    ROUND(AVG(s.renewable_share_pct) OVER (
        ORDER BY s.ts_utc ROWS BETWEEN 47 PRECEDING AND CURRENT ROW
    ), 2) AS rolling_24h_renewable_pct
FROM gb_slot_summary s
LEFT JOIN warehouse.fact_interconnector_market m
    ON s.ts_utc = m.ts_utc AND m.interconnector_code = 'NSL';


-- 2. North Sea Link (NSL) Cross-Border Flow & Price Impact Mart
CREATE OR REPLACE VIEW marts.vw_nsl_interconnector_analytics AS
SELECT
    t.ts_utc,
    t.date_utc,
    t.year,
    t.month,
    t.hour_utc,
    t.settlement_period,
    m.flow_mw AS nsl_flow_mw,
    ROUND(m.flow_mw * 0.5, 2) AS nsl_energy_mwh,
    CASE
        WHEN m.flow_mw > 10 THEN 'Import to GB (from NO2)'
        WHEN m.flow_mw < -10 THEN 'Export to NO2 (from GB)'
        ELSE 'Balanced / Zero Flow'
    END AS flow_direction,
    ROUND((ABS(m.flow_mw) / 1400.0) * 100, 2) AS nsl_utilization_pct,
    m.gb_system_price_gbp,
    ROUND(AVG(m.flow_mw) OVER (
        ORDER BY t.ts_utc ROWS BETWEEN 335 PRECEDING AND CURRENT ROW
    ), 2) AS rolling_7d_avg_flow_mw,
    ROUND(AVG(m.gb_system_price_gbp) OVER (
        PARTITION BY CASE
            WHEN m.flow_mw > 10 THEN 'Import'
            WHEN m.flow_mw < -10 THEN 'Export'
            ELSE 'Neutral'
        END
    ), 2) AS regime_avg_gb_price_gbp
FROM warehouse.dim_timestamp t
JOIN warehouse.fact_interconnector_market m
    ON t.ts_utc = m.ts_utc
WHERE m.interconnector_code = 'NSL';


-- 3. Underpins Trading Desk Hedged vs. Spot Exposure & Margin Mart
CREATE OR REPLACE VIEW marts.vw_underpins_trading_exposure AS
WITH slot_demand AS (
    SELECT
        d.ts_utc,
        SUM(d.scheduled_load_mw) AS total_scheduled_mw,
        SUM(d.actual_load_mw) AS total_actual_mw,
        SUM(d.actual_load_mw * 0.5) AS actual_demand_mwh,
        SUM((d.actual_load_mw - d.scheduled_load_mw) * 0.5) AS load_imbalance_mwh,
        SUM(d.actual_load_mw * 0.5 * d.retail_tariff_gbp) AS retail_revenue_gbp
    FROM underpins_internal.customer_demand_profile d
    GROUP BY d.ts_utc
),
slot_hedges AS (
    SELECT
        t.ts_utc,
        COALESCE(SUM(p.contracted_mw), 0) AS hedged_capacity_mw,
        COALESCE(SUM(p.contracted_mw * 0.5), 0) AS hedged_volume_mwh,
        COALESCE(
            SUM(p.contracted_mw * p.strike_price_gbp) / NULLIF(SUM(p.contracted_mw), 0),
            0
        ) AS weighted_ppa_strike_gbp
    FROM warehouse.dim_timestamp t
    LEFT JOIN underpins_internal.ppa_contracts p
        ON t.date_utc BETWEEN p.valid_from AND p.valid_to
        AND p.delivery_country = 'GB'
    GROUP BY t.ts_utc
)
SELECT
    t.ts_utc,
    t.date_utc,
    t.year,
    t.month,
    t.day_of_week,
    t.hour_utc,
    t.settlement_period,
    sd.total_scheduled_mw,
    sd.total_actual_mw,
    ROUND(sd.actual_demand_mwh, 2) AS actual_demand_mwh,
    ROUND(sd.load_imbalance_mwh, 2) AS load_imbalance_mwh,
    ROUND(sh.hedged_capacity_mw, 2) AS hedged_capacity_mw,
    ROUND(sh.hedged_volume_mwh, 2) AS hedged_volume_mwh,
    ROUND(sh.weighted_ppa_strike_gbp, 2) AS weighted_ppa_strike_gbp,
    -- Positive = Net Short (must buy extra power on UK spot market); Negative = Net Long (sell surplus to spot)
    ROUND(sd.actual_demand_mwh - sh.hedged_volume_mwh, 2) AS net_spot_exposure_mwh,
    ROUND(
        LEAST(sh.hedged_volume_mwh / NULLIF(sd.actual_demand_mwh, 0), 1.5) * 100, 2
    ) AS hedge_coverage_pct,
    COALESCE(m.gb_system_price_gbp, 0) AS gb_system_price_gbp,
    ROUND(sd.retail_revenue_gbp, 2) AS retail_revenue_gbp,
    ROUND(sh.hedged_volume_mwh * sh.weighted_ppa_strike_gbp, 2) AS ppa_hedge_cost_gbp,
    ROUND((sd.actual_demand_mwh - sh.hedged_volume_mwh) * COALESCE(m.gb_system_price_gbp, 0), 2) AS spot_settlement_cost_gbp,
    ROUND(
        sd.retail_revenue_gbp
        - (sh.hedged_volume_mwh * sh.weighted_ppa_strike_gbp)
        - ((sd.actual_demand_mwh - sh.hedged_volume_mwh) * COALESCE(m.gb_system_price_gbp, 0)),
        2
    ) AS net_trading_margin_gbp
FROM warehouse.dim_timestamp t
JOIN slot_demand sd ON t.ts_utc = sd.ts_utc
JOIN slot_hedges sh ON t.ts_utc = sh.ts_utc
LEFT JOIN warehouse.fact_interconnector_market m
    ON t.ts_utc = m.ts_utc AND m.interconnector_code = 'NSL';
