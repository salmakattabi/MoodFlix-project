-- Calendar, generated (no source). Key = YYYYMMDD, key 0 = unknown.
with days as (
    select d::date as full_date
    from generate_series('2026-01-01'::date, '2027-12-31'::date, interval '1 day') as d
)
select
    to_char(full_date, 'YYYYMMDD')::int          as date_key,
    full_date,
    trim(to_char(full_date, 'Day'))              as day_name,
    extract(isodow from full_date)::smallint     as day_of_week,      -- 1 = Monday
    extract(week from full_date)::smallint       as iso_week,
    trim(to_char(full_date, 'Month'))            as month_name,
    extract(month from full_date)::smallint      as month,
    extract(year from full_date)::smallint       as year,
    case
        when extract(month from full_date) in (12, 1, 2) then 'winter'
        when extract(month from full_date) in (3, 4, 5)  then 'spring'
        when extract(month from full_date) in (6, 7, 8)  then 'summer'
        else 'autumn'
    end                                          as season,
    extract(isodow from full_date) in (6, 7)     as is_weekend
from days

union all

select 0, null, 'Unknown', null, null, 'Unknown', null, null, 'unknown', null
