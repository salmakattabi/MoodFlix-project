-- One row per city per day.
-- * explodes the 8 days contained in each raw API answer
-- * the same day appears in several fetches (forecast of yesterday, today...):
--   we keep the value from the MOST RECENT fetch
-- * converts units (sunshine seconds -> hours) and groups WMO codes
{{ config(
    materialized='incremental',
    unique_key='city_day_key',
    incremental_strategy='delete+insert'
) }}

with raw as (
    select *
    from {{ source('bronze', 'weather_raw') }}
    {% if is_incremental() %}
      -- only fetches newer than what is already in this table
      where fetched_at > (select max(fetched_at) from {{ this }})
    {% endif %}
),

exploded as (
    select
        r.insee_code,
        r.fetch_date,
        r.fetched_at,
        d.day::date                                                     as weather_date,
        (r.payload->'daily'->'weather_code'       ->> (d.idx - 1)::int)::int     as weather_code,
        (r.payload->'daily'->'temperature_2m_max' ->> (d.idx - 1)::int)::numeric as temp_max_c,
        (r.payload->'daily'->'temperature_2m_min' ->> (d.idx - 1)::int)::numeric as temp_min_c,
        (r.payload->'daily'->'precipitation_sum'  ->> (d.idx - 1)::int)::numeric as precipitation_mm,
        (r.payload->'daily'->'sunshine_duration'  ->> (d.idx - 1)::int)::numeric as sunshine_seconds,
        (r.payload->'daily'->'wind_speed_10m_max' ->> (d.idx - 1)::int)::numeric as wind_max_kmh
    from raw r
    cross join lateral jsonb_array_elements_text(r.payload->'daily'->'time')
        with ordinality as d(day, idx)
),

latest_per_day as (
    select *,
           row_number() over (partition by insee_code, weather_date
                              order by fetched_at desc) as rn
    from exploded
)

select
    insee_code || '_' || to_char(weather_date, 'YYYYMMDD')   as city_day_key,
    insee_code,
    weather_date,
    weather_code,
    case
        when weather_code in (0, 1)                        then 'clear'
        when weather_code in (2, 3)                        then 'cloudy'
        when weather_code in (45, 48)                      then 'fog'
        when weather_code between 51 and 57                then 'drizzle'
        when weather_code between 61 and 67
          or weather_code between 80 and 82                then 'rain'
        when weather_code between 71 and 77
          or weather_code between 85 and 86                then 'snow'
        when weather_code between 95 and 99                then 'storm'
        else 'unknown'
    end                                                     as weather_group,
    round(temp_max_c, 1)                                    as temp_max_c,
    round(temp_min_c, 1)                                    as temp_min_c,
    round(precipitation_mm, 1)                              as precipitation_mm,
    round(sunshine_seconds / 3600.0, 1)                     as sunshine_hours,
    round(wind_max_kmh, 1)                                  as wind_max_kmh,
    weather_date >= (fetched_at at time zone 'Europe/Paris')::date as is_forecast,
    fetch_date,
    fetched_at
from latest_per_day
where rn = 1
