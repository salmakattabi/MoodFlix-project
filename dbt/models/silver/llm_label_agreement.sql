-- How often does the LLM second pass agree with the ORIGINAL labels of the movie pipeline?
-- Measured on the validation sample (movies already labeled, relabeled by the LLM).
-- One row per original mood + one 'ALL' row. Used by dim_movie as a quality gate.
with validation as (
    select
        upper(s.labeled_mood)                   as original_mood,
        upper(l.mood)                           as llm_mood
    from {{ source('bronze', 'movie_mood_llm') }} l
    join {{ ref('stg_movies') }} s on s.tmdb_id = l.tmdb_id
    where l.is_validation
      and l.prompt_version = '{{ var("llm_prompt_version") }}'
)

select
    coalesce(original_mood, 'ALL')              as original_mood,
    count(*)                                    as n_movies,
    round(avg((llm_mood = original_mood)::int), 3) as agreement,
    round(avg((llm_mood = 'UNKNOWN')::int), 3)  as share_unknown
from validation
group by rollup (original_mood)
