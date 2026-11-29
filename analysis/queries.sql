-- =====================================================================
--  MoodFlix — analytical queries (Project 2)
--  Project 1 covered Lyon only. Project 2 now includes the 300 largest
--  cities in metropolitan France and their upcoming events.
--  Q1–Q6 use real data only. Q7 analyses the recommendation logic
--  (real weather, cities, movies) over simulated requests; simulated
--  user behaviour (clicks, ratings) is deliberately NOT analysed.
--  Run (PowerShell): Get-Content analysis\queries.sql | docker compose exec -T warehouse psql -P pager=off -U moodflix -d moodflix
-- =====================================================================
\echo
\echo '=== Q1. What is the mood of French cities today, and which regions are the happiest?'
\echo '--- Q1a. Number of cities per mood today'
SELECT city_mood_code, COUNT(*) AS cities,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
FROM silver.city_mood_daily
WHERE weather_date = CURRENT_DATE
GROUP BY 1
ORDER BY 2 DESC;

\echo '--- Q1b. Regions ranked by share of JOYFUL cities today (>= 5 cities)'
SELECT c.region_name,
       COUNT(*) AS cities,
       ROUND(100.0 * AVG((m.city_mood_code = 'JOYFUL')::int), 1)      AS pct_joyful,
       ROUND(100.0 * AVG((m.city_mood_code = 'MELANCHOLIC')::int), 1) AS pct_melancholic
FROM silver.city_mood_daily m
JOIN gold.dim_city c ON c.insee_code = m.insee_code
WHERE m.weather_date = CURRENT_DATE
GROUP BY 1
HAVING COUNT(*) >= 5
ORDER BY pct_joyful DESC, cities DESC;

\echo
\echo '=== Q2. Which weather factors drive the city mood? (last 30 days, observed days)'
SELECT m.city_mood_code,
       COUNT(*)                              AS city_days,
       ROUND(AVG(m.sunshine_hours), 1)       AS avg_sun_h,
       ROUND(AVG(m.precipitation_mm), 1)     AS avg_rain_mm,
       ROUND(AVG(m.wind_max_kmh), 1)         AS avg_wind_kmh,
       ROUND(AVG(m.temp_max_c), 1)           AS avg_tmax_c,
       MODE() WITHIN GROUP (ORDER BY m.weather_group) AS most_frequent_sky
FROM silver.city_mood_daily m
WHERE m.weather_date BETWEEN CURRENT_DATE - 30 AND CURRENT_DATE - 1
GROUP BY 1
ORDER BY city_days DESC;

\echo
\echo '=== Q3. Happiest and gloomiest cities over the last 30 days (50 largest cities)'
WITH last30 AS (
    SELECT m.insee_code,
           AVG((m.city_mood_code = 'JOYFUL')::int)      AS joyful_share,
           AVG((m.city_mood_code = 'MELANCHOLIC')::int) AS melancholic_share,
           AVG(m.sunshine_hours)                        AS avg_sun_h
    FROM silver.city_mood_daily m
    WHERE m.weather_date BETWEEN CURRENT_DATE - 30 AND CURRENT_DATE - 1
    GROUP BY 1
)
(SELECT 'happiest' AS ranking, c.city_name, c.region_name,
        ROUND(100 * l.joyful_share, 0) AS pct_joyful_days,
        ROUND(100 * l.melancholic_share, 0) AS pct_melancholic_days,
        ROUND(l.avg_sun_h, 1) AS avg_sun_h
 FROM last30 l JOIN gold.dim_city c ON c.insee_code = l.insee_code
 WHERE c.population_rank <= 50
 ORDER BY l.joyful_share DESC, l.avg_sun_h DESC LIMIT 5)
UNION ALL
(SELECT 'gloomiest', c.city_name, c.region_name,
        ROUND(100 * l.joyful_share, 0), ROUND(100 * l.melancholic_share, 0), ROUND(l.avg_sun_h, 1)
 FROM last30 l JOIN gold.dim_city c ON c.insee_code = l.insee_code
 WHERE c.population_rank <= 50
 ORDER BY l.melancholic_share DESC, l.avg_sun_h LIMIT 5);

\echo
\echo '=== Q4. Movies that best match the current mood of a city, and movies of the opposite mood (example: Lyon)'
WITH city_today AS (
    SELECT m.city_mood_code, d.opposite_mood_code
    FROM silver.city_mood_daily m
    JOIN gold.dim_mood d ON d.mood_code = m.city_mood_code
    WHERE m.insee_code = '69123' AND m.weather_date = CURRENT_DATE
),
ranked AS (
    SELECT CASE WHEN mv.movie_mood_code = t.city_mood_code THEN 'matches Lyon'
                ELSE 'opposite of Lyon' END AS relation,
           mv.movie_mood_code, mv.title, mv.release_year, mv.tmdb_rating, mv.vote_count, mv.mood_source,
           ROW_NUMBER() OVER (PARTITION BY mv.movie_mood_code
                              ORDER BY (COALESCE(mv.vote_count,0) / (COALESCE(mv.vote_count,0) + 500.0)) * COALESCE(mv.tmdb_rating,6)
                                     + (500.0 / (COALESCE(mv.vote_count,0) + 500.0)) * 6 DESC) AS rn
    FROM gold.dim_movie mv
    CROSS JOIN city_today t
    WHERE mv.is_recommendable
      AND mv.movie_mood_code IN (t.city_mood_code, t.opposite_mood_code)
)
SELECT relation, movie_mood_code, title, release_year, tmdb_rating, vote_count, mood_source
FROM ranked
WHERE rn <= 5
ORDER BY relation, rn;

\echo
\echo '=== Q5. Where to go this week for a JOYFUL mood, and what to do there? (forecast + events)'
WITH week AS (
    SELECT m.insee_code,
           COUNT(*) FILTER (WHERE m.city_mood_code = 'JOYFUL') AS joyful_days,
           ROUND(AVG(m.sunshine_hours), 1)                     AS avg_sun_h,
           ROUND(AVG(m.temp_max_c), 1)                         AS avg_tmax_c
    FROM silver.city_mood_daily m
    WHERE m.weather_date BETWEEN CURRENT_DATE AND CURRENT_DATE + 6
    GROUP BY 1
),
events AS (
    SELECT insee_code,
           COUNT(*) FILTER (WHERE is_this_week)                          AS events_this_week,
           COUNT(*) FILTER (WHERE is_this_week AND event_mood_code = 'JOYFUL') AS joyful_events
    FROM gold.city_events_upcoming
    GROUP BY 1
)
SELECT c.city_name, c.region_name, w.joyful_days, w.avg_sun_h, w.avg_tmax_c,
       COALESCE(e.events_this_week, 0) AS events_this_week,
       COALESCE(e.joyful_events, 0)    AS joyful_events
FROM week w
JOIN gold.dim_city c ON c.insee_code = w.insee_code
LEFT JOIN events e ON e.insee_code = w.insee_code
ORDER BY w.joyful_days DESC, e.joyful_events DESC NULLS LAST, w.avg_sun_h DESC
LIMIT 10;

\echo
\echo '=== Q6. How do data availability and quality affect the recommendations?'
\echo '--- Q6a. Movies: from the raw catalogue to recommendable movies'
SELECT step, movies FROM (
          SELECT 1 AS n, 'raw movies (bronze)' AS step, COUNT(*) AS movies FROM bronze.movies
UNION ALL SELECT 2, 'removed: adult (official list and/or keywords)', COUNT(*) FROM silver.stg_movies WHERE is_removed_adult
UNION ALL SELECT 3, 'kept in dim_movie', COUNT(*) FROM gold.dim_movie WHERE movie_key <> 0
UNION ALL SELECT 4, '  mood from movie pipeline label', COUNT(*) FROM gold.dim_movie WHERE mood_source = 'labeled'
UNION ALL SELECT 5, '  mood from LLM second pass', COUNT(*) FROM gold.dim_movie WHERE mood_source = 'llm_title'
UNION ALL SELECT 6, '  mood from genre rule', COUNT(*) FROM gold.dim_movie WHERE mood_source = 'genre_rule'
UNION ALL SELECT 7, '  still unknown', COUNT(*) FROM gold.dim_movie WHERE mood_source = 'none' AND movie_key <> 0
UNION ALL SELECT 8, 'recommendable movies', COUNT(*) FROM gold.dim_movie WHERE is_recommendable
) x ORDER BY n;

\echo '--- Q6b. Recommendable movies per mood (CALM is the scarcest)'
SELECT movie_mood_code, COUNT(*) AS recommendable_movies
FROM gold.dim_movie WHERE is_recommendable
GROUP BY 1 ORDER BY 2 DESC;

\echo '--- Q6c. Events: what OpenAgenda gives vs what the app can recommend'
SELECT category,
       COUNT(*) AS events,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct,
       CASE WHEN category = 'work' THEN 'excluded' ELSE 'recommended' END AS in_app
FROM silver.stg_events
GROUP BY 1 ORDER BY 2 DESC;

\echo '--- Q6d. Weather coverage: cities with a mood for every day of the last 30 days'
SELECT COUNT(*) FILTER (WHERE days = 30) AS complete_cities,
       COUNT(*)                          AS cities,
       MIN(days)                         AS min_days
FROM (SELECT insee_code, COUNT(DISTINCT weather_date) AS days
      FROM silver.city_mood_daily
      WHERE weather_date BETWEEN CURRENT_DATE - 30 AND CURRENT_DATE - 1
      GROUP BY 1) x;

\echo
\echo '=== Q7. What does MoodFlix recommend? (recommendation logic on real weather, cities and movies;'
\echo '===      the 2,000 requests themselves are SIMULATED, so only the choices are analysed, not user behaviour)'
\echo '--- Q7a. Most suggested destination cities and the moods they were suggested for'
SELECT c.city_name, c.region_name,
       COUNT(*)                                                   AS times_suggested,
       ROUND(100.0 * AVG((f.match_score = 1)::int), 0)            AS pct_exact_mood_match,
       STRING_AGG(DISTINCT m.mood_code, ', ')                     AS suggested_for_moods
FROM gold.fact_recommendation f
JOIN gold.dim_city c ON c.city_key = f.recommended_city_key
JOIN gold.dim_mood m ON m.mood_key = f.target_mood_key
WHERE f.item_type = 'CITY'
GROUP BY 1, 2
ORDER BY times_suggested DESC
LIMIT 10;

\echo '--- Q7b. Most recommended movies per target mood (top 3 each)'
SELECT target_mood, title, times_recommended, mood_source FROM (
    SELECT m.mood_code AS target_mood, d.title, d.mood_source, COUNT(*) AS times_recommended,
           ROW_NUMBER() OVER (PARTITION BY m.mood_code ORDER BY COUNT(*) DESC, d.title) AS rn
    FROM gold.fact_recommendation f
    JOIN gold.dim_movie d ON d.movie_key = f.movie_key
    JOIN gold.dim_mood  m ON m.mood_key  = f.target_mood_key
    WHERE f.item_type = 'MOVIE'
    GROUP BY m.mood_code, d.title, d.mood_source
) x WHERE rn <= 3
ORDER BY target_mood, rn;

\echo '--- Q7c. Target moods asked for (depends on real city moods and on the option)'
SELECT m.mood_code AS target_mood, COUNT(DISTINCT f.request_id) AS requests,
       ROUND(100.0 * COUNT(DISTINCT f.request_id) / SUM(COUNT(DISTINCT f.request_id)) OVER (), 1) AS pct
FROM gold.fact_recommendation f
JOIN gold.dim_mood m ON m.mood_key = f.target_mood_key
GROUP BY 1 ORDER BY 2 DESC;
