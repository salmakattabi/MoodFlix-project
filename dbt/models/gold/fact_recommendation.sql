-- FACT: one row = one recommended ITEM (a movie OR a city) in one app request.
-- Requests are SIMULATED (silver.sim_requests) but the city mood comes from real weather,
-- the movies from the real catalogue and the cities from the real top-N list.
-- Recommendation logic:
--   * movies: recommendable movies whose mood = target mood, ranked by a quality score
--     (Bayesian TMDB rating) + a request-specific random term, top N per request
--   * city to visit: another city whose mood that day = target mood (random among them);
--     if none, a JOYFUL city; match_score tells which case it is
-- User behaviour (click / accepted = watched or visited / rating) is simulated,
-- more likely for better matches and better ranks. Deterministic: re-runs are identical.
with requests as (
    select * from {{ ref('sim_requests') }}
),

-- quality score of each recommendable movie (Bayesian average of the TMDB rating:
-- a 9/10 with 3 votes should not beat an 8/10 with 20,000 votes)
movie_quality as (
    select
        movie_key,
        movie_mood_code,
        mood_source,
        (coalesce(vote_count, 0) / (coalesce(vote_count, 0) + 500.0)) * coalesce(tmdb_rating, 6.0)
          + (500.0 / (coalesce(vote_count, 0) + 500.0)) * 6.0          as quality
    from {{ ref('dim_movie') }}
    where is_recommendable
),

-- candidate pool: the 300 best movies of each mood (keeps the join small)
movie_pool as (
    select * from (
        select *, row_number() over (partition by movie_mood_code order by quality desc, movie_key) as q_rank
        from movie_quality
    ) x
    where q_rank <= 300
),

movie_ranked as (
    select
        r.request_id,
        p.movie_key,
        p.mood_source,
        p.quality,
        row_number() over (
            partition by r.request_id
            order by p.quality + 1.5 * {{ sim_random("r.request_id || '_m_' || p.movie_key") }} desc, p.movie_key
        )                                                             as rank_in_type
    from requests r
    join movie_pool p on p.movie_mood_code = r.target_mood_code
),

movie_items as (
    select
        request_id,
        'MOVIE'                                                       as item_type,
        rank_in_type::smallint                                        as item_seq,
        rank_in_type::smallint                                        as rank_in_type,
        movie_key,
        0                                                             as recommended_city_key,
        'UNKNOWN'                                                     as recommended_city_mood_code,
        round(least(1.0, (case when mood_source = 'labeled' then 0.90 else 0.75 end)
                         + 0.01 * quality), 3)                        as match_score
    from movie_ranked
    where rank_in_type <= {{ var('sim_movies_per_request') }}
),

city_candidates as (
    select
        r.request_id,
        c.city_key,
        w.city_mood_code,
        (w.city_mood_code = r.target_mood_code)                       as is_exact_match,
        row_number() over (
            partition by r.request_id
            order by (w.city_mood_code = r.target_mood_code) desc,
                     (w.city_mood_code = 'JOYFUL') desc,
                     {{ sim_random("r.request_id || '_c_' || c.city_key") }}, c.city_key
        )                                                             as rank_in_type
    from requests r
    join {{ ref('city_mood_daily') }} w
      on w.weather_date = r.request_date
     and w.insee_code <> r.current_insee_code
    join {{ ref('dim_city') }} c on c.insee_code = w.insee_code and c.is_current_top_n
    where w.city_mood_code = r.target_mood_code or w.city_mood_code = 'JOYFUL'
),

city_items as (
    select
        request_id,
        'CITY'                                                        as item_type,
        ({{ var('sim_movies_per_request') }} + 1)::smallint           as item_seq,
        1::smallint                                                   as rank_in_type,
        0                                                             as movie_key,
        city_key                                                      as recommended_city_key,
        city_mood_code                                                as recommended_city_mood_code,
        case when is_exact_match then 1.000 else 0.500 end            as match_score
    from city_candidates
    where rank_in_type = 1
),

items as (
    select * from movie_items
    union all
    select * from city_items
),

behaviour as (   -- simulated user behaviour
    select
        i.*,
        {{ sim_random("i.request_id || '_click_' || i.item_seq") }}   as r_click,
        {{ sim_random("i.request_id || '_accept_' || i.item_seq") }}  as r_accept,
        {{ sim_random("i.request_id || '_rate_' || i.item_seq") }}    as r_rate
    from items i
),

outcomes as (
    select
        b.*,
        (b.r_click < 0.45 * b.match_score * (1.15 - 0.15 * b.rank_in_type)) as clicked,
        case when b.item_type = 'MOVIE' then 0.60 else 0.25 end        as p_accept
    from behaviour b
)

select
    o.request_id || '-' || o.item_seq                                 as recommendation_id,
    o.request_id,
    o.item_seq,
    o.item_type,
    r.reco_mode,
    r.weather_group,
    to_char(r.request_date, 'YYYYMMDD')::int                          as date_key,
    r.user_key,
    cc.city_key                                                       as current_city_key,
    m_city.mood_key                                                   as city_mood_key,
    m_user.mood_key                                                   as user_mood_key,
    m_target.mood_key                                                 as target_mood_key,
    o.movie_key,
    o.recommended_city_key,
    m_rec.mood_key                                                    as recommended_city_mood_key,
    o.rank_in_type,
    1                                                                 as recommendation_count,
    o.match_score,
    o.clicked::int                                                    as is_clicked,
    (o.clicked and o.r_accept < o.p_accept)::int                      as is_accepted,
    case when o.clicked and o.r_accept < o.p_accept
         then least(5, 2 + floor(o.r_rate * 3) + (o.match_score >= 0.9)::int)::smallint
    end                                                               as user_rating
from outcomes o
join requests r on r.request_id = o.request_id
join {{ ref('dim_city') }} cc on cc.insee_code = r.current_insee_code
join {{ ref('dim_mood') }} m_city   on m_city.mood_code   = r.city_mood_code
join {{ ref('dim_mood') }} m_user   on m_user.mood_code   = r.user_mood_code
join {{ ref('dim_mood') }} m_target on m_target.mood_code = r.target_mood_code
join {{ ref('dim_mood') }} m_rec    on m_rec.mood_code    = o.recommended_city_mood_code
