-- Singular test: fails if an adult title is still in dim_movie, whether it is
-- in TMDB's official adult list or detected by our keyword score.
select d.movie_key, d.title, 'tmdb_adult_list' as reason
from {{ ref('dim_movie') }} d
join {{ source('bronze', 'tmdb_adult_ids') }} a on a.tmdb_id = d.tmdb_id

union all

select movie_key, title, 'keywords'
from {{ ref('dim_movie') }}
where movie_key <> 0
  and ({{ adult_score("coalesce(title, '') || ' ' || coalesce(overview, '')") }} >= 2
       or ({{ adult_score("coalesce(title, '') || ' ' || coalesce(overview, '')") }} >= 1 and not has_genre))
