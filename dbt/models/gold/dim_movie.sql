-- Movies (descriptive only), WITHOUT adult titles (removed in silver.stg_movies).
-- movie_key = TMDB id: a stable integer that never changes for a movie.
-- Key 0 = "Not applicable" (e.g. a city recommendation row in the fact table).
--
-- Mood:
-- * labeled   : the mood given by the movie pipeline (never modified here)
-- * genre_rule: ONLY for movies labeled 'unknown', a mood deduced from the genres.
--               Each candidate rule was checked on the movies already labeled;
--               only rules that agree with the label >= 80 % of the time are kept:
--                 Horror / Thriller           -> TENSE  (88.2 % agreement)
--                 Comedy / Animation / Family -> JOYFUL (82.1 %)
--               Rejected: Documentary/History -> CALM (16 %), Drama/War -> MELANCHOLIC
--               (48 %), Action/Crime/... -> TENSE (64 %), Adventure/Fantasy/... -> JOYFUL (68 %)
-- * llm_title : ONLY for movies labeled 'unknown': second pass by an LLM that may use the
--               title and year (DAG label_movies_llm). Used only if, on the validation
--               sample, the LLM agrees with the original labels >= var llm_min_agreement.
-- * none      : still unknown -> never recommended
-- A movie is recommendable only if it has a known mood and at least one genre.
with movies as (
    select * from {{ ref('stg_movies') }}
    where not is_removed_adult
),

llm_gate as (     -- is the LLM pass reliable enough? (validation sample)
    select coalesce(max(agreement) filter (where original_mood = 'ALL'), 0)
             >= {{ var('llm_min_agreement') }}                     as use_llm
    from {{ ref('llm_label_agreement') }}
),

llm as (
    select l.tmdb_id, upper(l.mood) as llm_mood
    from {{ source('bronze', 'movie_mood_llm') }} l
    cross join llm_gate g
    where g.use_llm
      and not l.is_validation
      and l.prompt_version = '{{ var("llm_prompt_version") }}'
      and l.mood <> 'unknown'
),

genre_rule as (
    select
        tmdb_id,
        case
            when genres_json ?| array['Horror', 'Thriller']              then 'TENSE'
            when genres_json ?| array['Comedy', 'Animation', 'Family']   then 'JOYFUL'
        end                                                 as rule_mood
    from movies
)

select
    m.tmdb_id::int                                          as movie_key,
    m.tmdb_id,
    m.title,
    m.overview,
    m.genres_json->>0                                       as primary_genre,
    (select string_agg(g, '|') from jsonb_array_elements_text(m.genres_json) g) as genres,
    extract(year from m.release_date)::smallint             as release_year,
    (floor(extract(year from m.release_date) / 10) * 10)::int || 's' as decade,
    m.runtime_minutes,
    case
        when m.runtime_minutes is null then null
        when m.runtime_minutes < 90  then 'short'
        when m.runtime_minutes <= 130 then 'standard'
        else 'long'
    end                                                     as runtime_category,
    round(m.tmdb_rating::numeric, 1)                        as tmdb_rating,
    m.vote_count,
    case
        when m.labeled_mood <> 'UNKNOWN' then m.labeled_mood
        else coalesce(l.llm_mood, r.rule_mood, 'UNKNOWN')
    end                                                     as movie_mood_code,
    case
        when m.labeled_mood <> 'UNKNOWN' then 'labeled'
        when l.llm_mood is not null       then 'llm_title'
        when r.rule_mood is not null      then 'genre_rule'
        else 'none'
    end                                                     as mood_source,
    m.labeled_mood                                          as original_label,
    m.has_genre,
    (m.labeled_mood <> 'UNKNOWN' or l.llm_mood is not null or r.rule_mood is not null)
      and m.has_genre                                       as is_recommendable
from movies m
join genre_rule r using (tmdb_id)
left join llm l using (tmdb_id)

union all

select 0, null, 'Not applicable', null, null, null, null, null, null, null, null, null,
       'UNKNOWN', 'none', null, false, false
