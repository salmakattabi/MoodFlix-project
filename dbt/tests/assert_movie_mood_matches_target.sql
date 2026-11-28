-- Every recommended movie must have exactly the target mood of its request,
-- and must be recommendable (known mood, has a genre, not adult).
select f.recommendation_id, d.movie_mood_code, t.mood_code as target
from {{ ref('fact_recommendation') }} f
join {{ ref('dim_movie') }} d on d.movie_key = f.movie_key
join {{ ref('dim_mood') }}  t on t.mood_key  = f.target_mood_key
where f.item_type = 'MOVIE'
  and (d.movie_mood_code <> t.mood_code or not d.is_recommendable)
