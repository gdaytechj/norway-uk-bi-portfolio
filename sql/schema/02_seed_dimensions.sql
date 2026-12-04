-- Seed Reference Dimensions for GB & Norway Power Grid Analytics

INSERT INTO warehouse.dim_country (country_code, country_name, currency_code)
VALUES
    ('GB', 'United Kingdom', 'GBP'),
    ('NO', 'Norway (National)', 'NOK'),
    ('NO2', 'Norway South-West (NO2 Bidding Zone)', 'EUR')
ON CONFLICT (country_code) DO NOTHING;

INSERT INTO warehouse.dim_fuel_type (fuel_code, fuel_name, is_renewable)
VALUES
    ('WIND', 'Wind Power', TRUE),
    ('HYDRO', 'Hydroelectric Power', TRUE),
    ('SOLAR', 'Solar Photovoltaic', TRUE),
    ('NUCLEAR', 'Nuclear Power', FALSE),
    ('GAS', 'Natural Gas (CCGT/OCGT)', FALSE),
    ('BIOMASS', 'Biomass', TRUE),
    ('COAL', 'Coal', FALSE),
    ('OTHER', 'Other / Storage', FALSE)
ON CONFLICT (fuel_code) DO NOTHING;
