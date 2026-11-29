# Gold layer : star schema

One fact table (`fact_recommendation`) and five dimensions (see the star schema diagram).
This page documents the fact table, the simulation, the movie dimension and how the
parts of the project meet in the warehouse.

| Dimension | Built from | Rows | Notes |
|---|---|---|---|
| `dim_city` | API Géo (group `cities`) | 300 + key 0 | stable `city_key`, see README_weather.md |
| `dim_mood` | seed `moods.csv` | 5 | JOYFUL, CALM, TENSE, MELANCHOLIC, UNKNOWN + opposite mood |
| `dim_date` | generated | 2026–2027 + key 0 | |
| `dim_movie` | `bronze.movies` (movie pipeline) | see below | adult titles removed, mood completed |
| `dim_user` | simulated (dbt) | 200 + key 0 | home city weighted by population |

## Loading the movie pipeline into the warehouse

The movie teammate's labeled snapshot `movie_data/bronze_movies.dump` (12,085 movies)
is restored into the same warehouse (once). On Windows PowerShell, `<` redirection does not
exist, so the file is copied into the container first (from the repository root):

```
docker compose cp movie_data\bronze_movies.dump warehouse:/tmp/bronze_movies.dump
docker compose exec warehouse pg_restore --single-transaction --no-owner --no-privileges -U moodflix -d moodflix /tmp/bronze_movies.dump
```

## `dim_movie`: removing adult titles

**Finding.** The movie pipeline downloads TMDB with `include_adult=true`
(`movie_data/tmdb/tmdb_movies.py`). Inspecting a sample of unlabeled movies showed
mostly pornographic titles, and the labeler had given some of them a mood
(e.g. 183 JOYFUL): MoodFlix would have recommended them.

**Rule.** A movie is removed when **either**:

1. it is in TMDB's **official list of adult movies** — daily export
   `adult_movie_ids_MM_DD_YYYY.json.gz`, loaded every day by the task group
   `adult_list` of `moodflix_daily` into `bronze.tmdb_adult_ids` (146,403 adult movies in
   TMDB on 28/11/2026; **2,079 of our 12,085 movies**), **or**
2. our **keyword score** says so (macro `adult_score`): unambiguous terms count 2,
   ambiguous ones count 1; adult if score ≥ 2, or ≥ 1 without any genre.

Why both: the official list is filled by contributors and misses some titles
(e.g. *Wax On, F\*\*\* Off*); the keywords miss others (e.g. *The Devil in Miss Jones:
The Resurrection*). Why a score and not single words: one ambiguous word appears in real
films — "pussy" (the cat in *Tom and Jerry*), "hardcore" (*Top Gear*), "xXx" (Vin Diesel),
"porn" in the plot of *The Nice Guys*. These films are kept, and are not in TMDB's adult
list either.

**Result on real data (28/11/2026)**

| `removal_reason` | Movies |
|---|---|
| `both` (official list and keywords) | 1,270 |
| `tmdb_adult_list` only | 809 |
| `keywords` only | 8 |
| **removed** | **2,087** of 12,085 |
| kept | 9,998 |

Our keywords were precise (1,270 of the 1,278 titles they flag are also in the official
list, 99.4 %) but missed 809 adult titles that only the official list knows: combining
both sources was necessary. Recommendable movies after cleaning: **7,171**
(TENSE 3,143, JOYFUL 2,643, MELANCHOLIC 1,081, CALM 304).

`silver.stg_movies` keeps every movie with `removal_reason`
(`tmdb_adult_list`, `keywords`, `both`) as an audit trail; `gold.dim_movie` keeps only
safe movies. The dbt test `assert_no_adult_movie_recommendable` fails the pipeline if
any title of the official list or with an adult keyword score is still in `dim_movie`.

Recommended fix at the source (movie pipeline): `'include_adult': 'false'`.

## `dim_movie`: completing unknown moods

The labeler answers `unknown` on purpose when the genres and overview give too little
evidence, or when two moods are equally plausible. For these movies we tested genre rules
**on the movies already labeled** and kept only rules that agree with the label at least
80 % of the time:

| Rule | Agreement with labels | Kept |
|---|---|---|
| Horror / Thriller → TENSE | 88.2 % | yes |
| Comedy / Animation / Family → JOYFUL | 82.1 % | yes |
| Adventure / Fantasy / Music / Romance → JOYFUL | 67.9 % | no |
| Action / Crime / Mystery / SF / Western → TENSE | 63.9 % | no |
| Drama / War → MELANCHOLIC | 48.0 % | no |
| Documentary / History → CALM | 16.0 % | no |

Labeled documentaries are spread across all moods (joyful 31 %, melancholic 29 %,
tense 25 %, calm 15 %): the genre says nothing about the mood. We also tried a text
classifier (TF-IDF + logistic regression on overview and genres): 95.5 % agreement on
labeled movies when confident, but on unknown movies it mostly labeled pornographic
titles as JOYFUL — good scores on easy data do not transfer to the hard cases, so it was
not used.

### Second labeling pass with an LLM (title + year)

The first labeler was not allowed to use the title or its knowledge of the film (hence
*Interstellar* = unknown). The manual DAG **`label_movies_llm`** asks an LLM
(DeepSeek `deepseek-flash`, credentials in `.env`: `LLM_API_KEY`, `LLM_BASE_URL`,
`LLM_MODEL`) for the mood of every **unknown, non-adult** movie, giving it the **title and
year** too, 20 movies per call, 4 calls in parallel, results in `bronze.movie_mood_llm`
(resumable; original labels never modified). It also relabels a **validation sample of
300 movies already labeled** by the movie pipeline.

**Quality gate.** `silver.llm_label_agreement` measures the agreement on the validation
sample; `dim_movie` uses the LLM labels only if it is ≥ `llm_min_agreement` (dbt var, 0.70).

**Result (28/11/2026):** 3,412 movies labeled in 8 min 44 s, 0 failed batch.

| Original mood | Validation movies | Agreement |
|---|---|---|
| ALL | 300 | **92.3 %** |
| MELANCHOLIC | 46 | 95.7 % |
| TENSE | 129 | 93.8 % |
| JOYFUL | 109 | 90.8 % |
| CALM | 16 | 81.3 % (small sample) |

2,954 unknown movies got a mood (`llm_title`: TENSE 984, JOYFUL 827, CALM 611,
MELANCHOLIC 532); only 134 remain unknown. Recommendable movies: **7,171 → 9,057**, and
CALM, the poorest mood, gains 611 movies. Examples: *Interstellar* → tense,
*Blade Runner 2049* → melancholic, *Bohemian Rhapsody* → joyful.

Limit: the agreement is measured on movies the first labeler could label (rather clear
cases); on the ambiguous unknown movies the LLM is probably less accurate.

Priority in `dim_movie`: `labeled` (movie pipeline) > `llm_title` > `genre_rule` > `none`.

`mood_source` = `labeled` (movie pipeline), `llm_title`, `genre_rule`, or `none`.
`is_recommendable` = known mood **and** at least one genre.

## `fact_recommendation`

**Grain: one row = one recommended item (a MOVIE or a CITY) in one app request.**
A request with 5 movies and 1 city to visit = 6 rows (`item_seq` 1–5 movies, 6 city).
Primary key `recommendation_id` = `request_id` + `item_seq`.

| Column | Meaning |
|---|---|
| `request_id`, `item_seq`, `item_type`, `reco_mode`, `weather_group` | degenerate attributes |
| `date_key`, `user_key`, `current_city_key` | when, who, where |
| `city_mood_key`, `user_mood_key`, `target_mood_key` | mood of the city that day (real weather), mood typed by the user (options 3–4, else UNKNOWN), mood the recommendation aims for |
| `movie_key` / `recommended_city_key`, `recommended_city_mood_key` | the item (0 = not applicable) |
| `rank_in_type`, `recommendation_count`, `match_score` | measures of the recommendation |
| `is_clicked`, `is_accepted`, `user_rating` | measures of what the user did (accepted = movie watched / city visited) |

**Target mood** (the 4 options of the app):
`MATCH_CITY` → city mood, `OPPOSITE_CITY` → opposite(city mood),
`KEEP_USER_MOOD` → user mood, `CHANGE_USER_MOOD` → opposite(user mood)
(`dim_mood.opposite_mood_code`: JOYFUL ↔ MELANCHOLIC, CALM ↔ TENSE).

**Recommendation logic** (dbt, SQL):

* movies: recommendable movies of the target mood, ranked by a **Bayesian average** of the
  TMDB rating (a 9/10 with 3 votes must not beat an 8/10 with 20,000 votes:
  `v/(v+500)·R + 500/(v+500)·6.0`) plus a request-specific random term, top 5;
* city to visit: another top-N city whose mood that day = target mood (`match_score` 1.0);
  if none, a JOYFUL city (`match_score` 0.5).

### Simulation (no real users yet)

The app has no users yet, so **users, requests and user behaviour are simulated**, while
**city moods (real weather), cities and movies are real**. Parameters are dbt vars
(`dbt_project.yml`): `sim_start_date`, `sim_end_date` (30 days), `sim_n_users` (200),
`sim_n_requests` (2,000), `sim_movies_per_request` (5).

* option mix: MATCH_CITY 35 %, OPPOSITE_CITY 25 %, KEEP_USER_MOOD 20 %, CHANGE_USER_MOOD 20 %;
* user mood (options 3–4): people asking to *change* their mood are more often melancholic;
* behaviour: click probability grows with `match_score` and decreases with rank; 60 % of
  clicked movies are watched, 25 % of clicked cities are visited; ratings 2–5.

Everything uses a **deterministic pseudo-random** function (macro `sim_random`, a hash of
a text seed): re-running dbt gives exactly the same rows (checked: identical row count
and checksums after a second `dbt build`). Behaviour figures (click rates…) describe the
simulation, not real users; they are only used to show that the model answers the
analytical questions.

The weather history needed for 30 days of requests was backfilled once by triggering
the weather pipeline with config `{"past_days": 31}` (today: trigger `moodflix_daily`
with this config; Open-Meteo allows 92 days).

### Tests on the fact table

`recommendation_id` unique; relationships of every key to its dimension; accepted values
of `item_type`, `reco_mode`, `is_accepted`; singular tests:
`assert_fact_items_consistent` (a MOVIE row has a movie and no city, and vice versa),
`assert_movie_mood_matches_target` (every recommended movie has exactly the target mood
and is recommendable), `assert_accepted_implies_clicked`.
