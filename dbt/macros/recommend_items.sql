{% macro recommend_items(request_sql) %}
with requests as (
    select r.*, u.user_key, d.date_key, c.city_key as current_city_key,
           w.weather_group, cm.mood_key as city_mood_key, um.mood_key as user_mood_key,
           case r.reco_mode
               when 'follow_city_mood' then cm.mood_code
               when 'against_city_mood' then cm.opposite_mood_code
               when 'follow_your_heart' then um.mood_code
           end as target_code
    from ({{ request_sql }}) r
    join {{ ref('dim_user') }} u on u.user_id = r.user_id
    join {{ ref('dim_date') }} d on d.full_date = r.request_date::date
    join {{ ref('dim_city') }} c on c.insee_code = r.current_city_id::text
    join {{ ref('city_mood_daily') }} w
      on w.insee_code = c.insee_code and w.weather_date = d.full_date
    join {{ ref('dim_mood') }} cm on cm.mood_code = w.city_mood_code
    join {{ ref('dim_mood') }} um on um.mood_code = r.user_mood
),
movie_candidates as (
    select r.request_id, m.movie_key, m.release_year,
           row_number() over (
               partition by r.request_id, m.release_year order by m.movie_key
           ) as rank_in_year
    from requests r
    join {{ ref('dim_movie') }} m on m.movie_mood_code = r.target_code
    where r.target_code <> 'UNKNOWN'
),
items as (
    -- Take one film per known year before taking a second from any year.
    select request_id, 'movie' as item_type, movie_key,
           null::int as recommended_city_key, null::int as recommended_city_mood_key,
           row_number() over (
               partition by request_id
               order by release_year is null, rank_in_year, release_year desc, movie_key
           ) as rank_in_type
    from movie_candidates
    union all
    -- Suggest another city with the target mood on the request date.
    select r.request_id, 'city', null, c.city_key, cm.mood_key,
           row_number() over (partition by r.request_id order by c.population_rank nulls last, c.insee_code)
    from requests r
    join {{ ref('city_mood_daily') }} w
      on w.weather_date = r.request_date::date and w.city_mood_code = r.target_code
    join {{ ref('dim_city') }} c on c.insee_code = w.insee_code
    join {{ ref('dim_mood') }} cm on cm.mood_code = w.city_mood_code
    where c.city_key <> r.current_city_key and r.target_code <> 'UNKNOWN'
)
select r.request_id,
       (row_number() over (partition by r.request_id order by (i.item_type = 'city'), i.rank_in_type))::int as item_seq,
       i.item_type, r.reco_mode, r.weather_group, r.date_key, r.user_key,
       r.current_city_key, r.city_mood_key, r.user_mood_key, target.mood_key as target_mood_key,
       i.movie_key, i.recommended_city_key, i.recommended_city_mood_key,
       i.rank_in_type::int, 1 as recommendation_count, 1.0::float as match_score,
       null::int as is_clicked, null::int as is_accepted, null::int as user_rating
from requests r
join items i on i.request_id = r.request_id
join {{ ref('dim_mood') }} target on target.mood_code = r.target_code
where (i.item_type = 'movie' and i.rank_in_type <= 3)
   or (i.item_type = 'city' and i.rank_in_type = 1)
{% endmacro %}
