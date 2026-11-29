-- One row per city per day.
-- * explodes the 8 days contained in each raw API answer
-- * the same day appears in several fetches (forecast of yesterday, today...):
--   we keep the value from the MOST RECENT fetch
-- * converts units (sunshine seconds -> hours) and groups WMO codes
-- * weather_group = the sky of MOST of the day: the most frequent group among the
--   daytime hours 08:00-19:59 (hourly codes). The daily WMO code of Open-Meteo is the
--   WORST hour of the day (one shower = "rain" even with 0 mm), it is kept as
--   worst_weather_code / worst_weather_group (a storm at any hour still makes the day TENSE).
--   Old fetches without hourly data fall back to the daily code.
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

hourly as (   -- one row per daytime hour
    select
        r.insee_code,
        r.fetched_at,
        left(h.ts, 10)::date                                            as weather_date,
        {{ weather_group("(r.payload->'hourly'->'weather_code' ->> (h.idx - 1)::int)::int") }} as hour_group
    from raw r
    cross join lateral jsonb_array_elements_text(r.payload->'hourly'->'time')
        with ordinality as h(ts, idx)
    where substr(h.ts, 12, 2)::int between 8 and 19
),

dominant as (   -- most frequent group of the day; tie -> the wetter / more severe one
    select insee_code, fetched_at, weather_date, hour_group as dominant_group, n_hours
    from (
        select insee_code, fetched_at, weather_date, hour_group, count(*) as n_hours,
               row_number() over (
                   partition by insee_code, fetched_at, weather_date
                   order by count(*) desc,
                            array_position(array['storm','snow','rain','drizzle','fog','cloudy','clear'],
                                           hour_group)
               ) as rn
        from hourly
        group by 1, 2, 3, 4
    ) x
    where rn = 1
),

latest_per_day as (
    select *,
           row_number() over (partition by insee_code, weather_date
                              order by fetched_at desc) as rn
    from exploded e
    left join dominant d using (insee_code, fetched_at, weather_date)
)

select
    insee_code || '_' || to_char(weather_date, 'YYYYMMDD')   as city_day_key,
    insee_code,
    weather_date,
    coalesce(dominant_group, {{ weather_group('weather_code') }}) as weather_group,
    dominant_group is not null                              as is_group_from_hourly,
    weather_code                                            as worst_weather_code,
    {{ weather_group('weather_code') }}                     as worst_weather_group,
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
