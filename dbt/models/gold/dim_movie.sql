select
    tmdb_id as movie_key,
    tmdb_id::text as movie_id,
    title,
    overview,
    array_to_string(array(select jsonb_array_elements_text(genres)), ', ') as genres,
    extract(year from release_date)::int as release_year,
    to_char(date_trunc('decade', release_date), 'YYYY"s"') as decade,
    movie_mood_code,
    tmdb_rating,
    vote_count
from {{ source('bronze', 'movies') }}
