-- One row per city, from the LATEST monthly load of bronze.cities_raw.
-- Flattens the raw JSON into clean typed columns.
with latest as (
    select *
    from {{ source('bronze', 'cities_raw') }}
    where ingestion_date = (select max(ingestion_date) from {{ source('bronze', 'cities_raw') }})
)

select
    insee_code,
    payload->>'nom'                                        as city_name,
    payload->>'codeDepartement'                            as department_code,
    payload->'departement'->>'nom'                         as department_name,
    payload->>'codeRegion'                                 as region_code,
    payload->'region'->>'nom'                              as region_name,
    (payload->>'population')::integer                      as population,
    population_rank,
    -- GeoJSON order is [longitude, latitude]
    (payload->'centre'->'coordinates'->>1)::numeric(8,5)   as latitude,
    (payload->'centre'->'coordinates'->>0)::numeric(8,5)   as longitude,
    ingestion_date                                         as loaded_on
from latest
