-- SIMULATED app requests (one row per request), deterministic.
-- Each request: a user, a day in [sim_start_date, sim_end_date], an option (reco_mode),
-- and for options 3-4 the mood the user typed. The city mood comes from the REAL weather
-- of the user's home city that day (silver.city_mood_daily).
--   MATCH_CITY       (35 %): target = city mood
--   OPPOSITE_CITY    (25 %): target = opposite(city mood)
--   KEEP_USER_MOOD   (20 %): target = user mood
--   CHANGE_USER_MOOD (20 %): target = opposite(user mood)
with params as (
    select '{{ var("sim_start_date") }}'::date as start_date,
           '{{ var("sim_end_date") }}'::date   as end_date,
           {{ var('sim_n_requests') }}::int    as n_requests,
           {{ var('sim_n_users') }}::int       as n_users
),

draws as (
    select
        r                                                            as request_no,
        'R' || lpad(r::text, 5, '0')                                 as request_id,
        {{ sim_random("'req_user_' || r") }}                         as r_user,
        {{ sim_random("'req_day_' || r") }}                          as r_day,
        {{ sim_random("'req_hour_' || r") }}                         as r_hour,
        {{ sim_random("'req_mode_' || r") }}                         as r_mode,
        {{ sim_random("'req_mood_' || r") }}                         as r_mood
    from generate_series(1, (select n_requests from params)) as r
),

requests as (
    select
        d.request_id,
        1 + floor(d.r_user * p.n_users)::int                         as user_key,
        p.start_date + floor(d.r_day * (p.end_date - p.start_date + 1))::int as request_date,
        case when d.r_hour < 0.7 then 18 + floor(d.r_hour / 0.7 * 5)::int   -- evenings
             else 10 + floor((d.r_hour - 0.7) / 0.3 * 8)::int end   as request_hour,
        case when d.r_mode < 0.35 then 'MATCH_CITY'
             when d.r_mode < 0.60 then 'OPPOSITE_CITY'
             when d.r_mode < 0.80 then 'KEEP_USER_MOOD'
             else 'CHANGE_USER_MOOD' end                             as reco_mode,
        d.r_mood
    from draws d cross join params p
)


, with_moods as (
select
    r.request_id,
    r.user_key,
    r.request_date,
    (r.request_date + make_interval(hours => r.request_hour))       as requested_at,
    r.reco_mode,
    u.home_insee_code                                               as current_insee_code,
    w.weather_group,
    w.city_mood_code,
    case
        when r.reco_mode in ('MATCH_CITY', 'OPPOSITE_CITY') then 'UNKNOWN'   -- not asked
        when r.reco_mode = 'CHANGE_USER_MOOD' then                 -- people who want to change: often sad
            case when r.r_mood < 0.50 then 'MELANCHOLIC' when r.r_mood < 0.75 then 'TENSE'
                 when r.r_mood < 0.90 then 'CALM' else 'JOYFUL' end
        else
            case when r.r_mood < 0.40 then 'JOYFUL' when r.r_mood < 0.65 then 'CALM'
                 when r.r_mood < 0.85 then 'MELANCHOLIC' else 'TENSE' end
    end                                                             as user_mood_code
from requests r
join {{ ref('dim_user') }} u on u.user_key = r.user_key
join {{ ref('city_mood_daily') }} w
  on w.insee_code = u.home_insee_code
 and w.weather_date = r.request_date
)

select
    m.*,
    case
        when m.reco_mode = 'MATCH_CITY'       then m.city_mood_code
        when m.reco_mode = 'OPPOSITE_CITY'    then cm.opposite_mood_code
        when m.reco_mode = 'KEEP_USER_MOOD'   then m.user_mood_code
        when m.reco_mode = 'CHANGE_USER_MOOD' then um.opposite_mood_code
    end                                                             as target_mood_code
from with_moods m
join {{ ref('dim_mood') }} cm on cm.mood_code = m.city_mood_code
join {{ ref('dim_mood') }} um on um.mood_code = m.user_mood_code
