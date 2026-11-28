-- Cities (descriptive only). Incremental so that city_key NEVER changes:
--   * a city already in the table keeps its key
--   * a new city (entering the top N) gets the next free key
--   * a city leaving the top N stays (old facts still point to it),
--     with is_current_top_n = false and population_rank = null
-- Key 0 = "Not applicable" (e.g. no city recommended on a movie row).
{{ config(
    materialized='incremental',
    unique_key='insee_code',
    incremental_strategy='delete+insert'
) }}

with src as (
    select insee_code, city_name, department_code, department_name,
           region_code, region_name, population, population_rank,
           latitude, longitude, true as is_current_top_n
    from {{ ref('stg_cities') }}

    union all

    select 'N/A', 'Not applicable', null, null, null, null, null, null,
           null, null, false
)

{% if is_incremental() %}
, existing as (
    select * from {{ this }}
),

max_key as (
    select coalesce(max(city_key), 0) as m from {{ this }}
),

current_cities as (
    select
        s.*,
        coalesce(
            e.city_key,
            mk.m + row_number() over (partition by e.city_key is null
                                      order by s.population_rank, s.insee_code)
        ) as city_key
    from src s
    left join existing e on e.insee_code = s.insee_code
    cross join max_key mk
),

dropped_cities as (   -- in the table but no longer in the top N
    select e.insee_code, e.city_name, e.department_code, e.department_name,
           e.region_code, e.region_name, e.population, null::int as population_rank,
           e.latitude, e.longitude, false as is_current_top_n, e.city_key
    from existing e
    where e.insee_code not in (select insee_code from src)
),

keyed as (
    select * from current_cities
    union all
    select * from dropped_cities
)
{% else %}
, keyed as (
    select
        s.*,
        case when s.insee_code = 'N/A' then 0
             else row_number() over (order by s.population_rank, s.insee_code)
        end as city_key
    from src s
)
{% endif %}

select
    city_key::int                as city_key,
    insee_code,
    city_name,
    department_code,
    department_name,
    region_code,
    region_name,
    'FR'                         as country_code,
    'France'                     as country_name,
    population,
    population_rank,
    is_current_top_n,
    latitude,
    longitude
from keyed
