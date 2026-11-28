-- All movies of the movie pipeline, with an ADULT flag and the reason why.
-- The movie pipeline downloads TMDB with include_adult=true, so adult titles are mixed in.
-- A movie is removed (is_removed_adult) when:
--   * it is in TMDB's OFFICIAL list of adult movies (bronze.tmdb_adult_ids), OR
--   * our keyword score says so (macro adult_score: >= 2, or >= 1 without genre),
--     safety net for adult titles that TMDB contributors did not flag.
-- This model keeps every movie (audit trail); gold.dim_movie keeps only safe ones.
with movies as (
    select
        m.tmdb_id,
        m.title,
        m.overview,
        m.release_date,
        m.runtime_minutes,
        m.tmdb_rating,
        m.vote_count,
        coalesce(m.genres, '[]'::jsonb)                         as genres_json,
        upper(m.source_document->>'mood')                       as labeled_mood,
        {{ adult_score("coalesce(m.title, '') || ' ' || coalesce(m.overview, '')") }} as adult_keyword_score,
        exists (select 1 from {{ source('bronze', 'tmdb_adult_ids') }} a
                where a.tmdb_id = m.tmdb_id)                    as is_official_adult
    from {{ source('bronze', 'movies') }} m
),

flagged as (
    select
        *,
        jsonb_array_length(genres_json) > 0                     as has_genre,
        (adult_keyword_score >= 2
         or (adult_keyword_score >= 1 and jsonb_array_length(genres_json) = 0)) as is_keyword_adult
    from movies
)

select
    *,
    (is_official_adult or is_keyword_adult)                     as is_removed_adult,
    case
        when is_official_adult and is_keyword_adult then 'both'
        when is_official_adult                      then 'tmdb_adult_list'
        when is_keyword_adult                       then 'keywords'
    end                                                         as removal_reason
from flagged
