# MoodFlix : What should France watch (or do) tonight ? 🍿

"*What if your city's mood could decide what you watch tonight… or tell you to go out instead ?*"

- 🌧️ Rainy in Brest ? Here is a cosy movie. ☀️ Sunny in Marseille ? Here is a comedy… or a match downtown.
- 😢 Feeling down and want to change your mood ? MoodFlix picks the opposite vibe, and maybe a city to visit.
- 🛋️ Too long on the couch ? MoodFlix sends you sarcastic reminders that real life has concerts too.

MoodFlix is a **data engineering project**: it estimates the daily **mood of the 300 largest
cities of metropolitan France** from real weather, and recommends **movies**, **events** and
**cities to visit** that match (or change) that mood.

## What changed since Project 1

| Project 1 (brief) | Project 2 (built) |
|---|---|
| Lyon only | **300 largest cities** of metropolitan France (API Géo, > 27,500 inhabitants) |
| Weather, events, public transport, movies | Weather, events, movies, cities; **transport dropped** (no open real-time source for 300 cities) |
| Planned star schema `FACT_CITY_MOOD` + `DIM_TRANSPORT`… | Built star schema `fact_recommendation` + 5 dimensions |
| 5 questions about Lyon | **7 questions** about French cities ([results](analysis/RESULTS.md)) |
| — | Adult titles removed from the movie catalogue (official TMDB list + keywords) |
| — | Second movie-labeling pass with an LLM (92.3 % agreement on validation) |
| — | Events with **sarcastic punchlines** that push users to go out |
| Separate scripts per teammate | **One daily Airflow DAG** (5 task groups + dbt) and **one** `docker compose` for everything |
| — | **Demo web app**: locates you, shows today's weather as an animated background, recommends |

## The app, in 4 options

| Option | The movies we recommend have… |
|---|---|
| `MATCH_CITY` | the **same mood** as the user's city today |
| `OPPOSITE_CITY` | the **opposite mood** of the city (sunny city → melancholic movie) |
| `KEEP_USER_MOOD` | the mood the user **typed** |
| `CHANGE_USER_MOOD` | the **opposite** of the mood the user typed |

Moods: **JOYFUL**, **CALM**, **TENSE**, **MELANCHOLIC** (opposites: JOYFUL ↔ MELANCHOLIC,
CALM ↔ TENSE). The city mood of a day comes from its weather, first rule that matches:

| City mood | Rule |
|---|---|
| TENSE | storm at any hour, or wind ≥ 50 km/h, or max temperature ≥ 35 °C |
| MELANCHOLIC | rain ≥ 2 mm, or less than 1 h of sunshine |
| JOYFUL | sunshine ≥ 5 h and rain < 1 mm |
| CALM | everything else |

The sky shown to the user (`weather_group`: clear, cloudy, rain…) is the **most frequent
sky of the daytime hours** (08:00–19:59, hourly codes), not the worst hour of the day. Each answer also suggests **a city to visit** whose mood that day is the
target mood, and the **events** of the user's city and of that city.

## 🏗️ Architecture

```mermaid
flowchart LR
    subgraph Sources
        G[API Géo<br/>French communes]
        W[Open-Meteo<br/>daily weather]
        E[OpenAgenda<br/>public events]
        T[TMDB<br/>movies + official adult list]
        M[(MongoDB<br/>movies)]
        L[DeepSeek LLM<br/>mood labels]
    end
    subgraph Airflow["Airflow: DAG moodflix_daily (06:00 UTC) + manual DAG"]
        D1[cities]
        D2[weather]
        D3[events]
        D4[adult_list]
        D5[movies]
        D6[label_movies_llm<br/>manual]
        R[refresh_warehouse<br/>dbt build]
    end
    subgraph Postgres["PostgreSQL warehouse"]
        B[(bronze<br/>raw JSON)]
        S[(silver<br/>clean, moods)]
        GO[(gold<br/>star schema)]
    end
    G --> D1 --> B
    W --> D2 --> B
    E --> D3 --> B
    T --> D4 --> B
    T --> D5 --> M --> D5 --> B
    L --> D6 --> B
    D2 & D3 & D4 & D5 --> R
    B -- dbt --> S -- dbt --> GO
    GO --> APP[Demo web app<br/>localhost:8090]
```

* **One daily DAG**, `moodflix_daily`: five task groups load **bronze** (raw API answers
  kept as JSONB, quality checks before loading, idempotent delete + insert per run date).
  Weather and events wait for the cities.
* Its last task, `refresh_warehouse`, runs `dbt build` (all **silver** and **gold**
  models + all tests) **only if every group succeeded**, so a broken source never
  publishes half-updated tables.
* Manual DAGs: `label_movies_llm` (second labeling pass) and `movies_replay`
  (movies of one past release day).

### Star schema (gold)

```mermaid
erDiagram
    DIM_DATE  ||--o{ FACT_RECOMMENDATION : date_key
    DIM_USER  ||--o{ FACT_RECOMMENDATION : user_key
    DIM_CITY  ||--o{ FACT_RECOMMENDATION : "current / recommended city"
    DIM_MOVIE ||--o{ FACT_RECOMMENDATION : movie_key
    DIM_MOOD  ||--o{ FACT_RECOMMENDATION : "city / user / target / recommended city mood"
    FACT_RECOMMENDATION {
        string recommendation_id PK
        string request_id
        string item_type "MOVIE or CITY"
        string reco_mode
        string weather_group
        float match_score
        int is_clicked
        int is_accepted
        int user_rating
    }
    DIM_CITY { int city_key PK  string city_name  string region_name  int population }
    DIM_MOVIE { int movie_key PK  string title  string genres  string movie_mood_code  string mood_source }
    DIM_MOOD { int mood_key PK  string mood_code  string opposite_mood_code }
    DIM_USER { int user_key PK  string age_group  string home_city_name }
    DIM_DATE { int date_key PK  date full_date  string season }
```

Grain: **one row = one recommended item** (a movie or a city) in one app request.
Details: [README_star_schema.md](README_star_schema.md).

### dbt lineage

```mermaid
flowchart LR
    cr[bronze.cities_raw] --> sc[stg_cities] --> dc[dim_city]
    wr[bronze.weather_raw] --> sw[stg_weather_daily] --> cm[city_mood_daily]
    sc --> cm
    er[bronze.events_raw] --> se[stg_events] --> ce[city_events_upcoming]
    dc --> ce
    mv[bronze.movies] --> sm[stg_movies] --> dm[dim_movie]
    ad[bronze.tmdb_adult_ids] --> sm
    ll[bronze.movie_mood_llm] --> la[llm_label_agreement] --> dm
    ll --> dm
    seeds[seeds: moods, event_categories, event_punchlines] --> dmo[dim_mood]
    seeds --> ce
    dd[dim_date]
    du[dim_user]
    dc --> du
    du --> sr[sim_requests]
    cm --> sr
    sr --> f[fact_recommendation]
    dm --> f
    dc --> f
    dmo --> f
    cm --> f
```

## 🔎 Meet the data

| Source | What | Access | Refresh |
|---|---|---|---|
| [API Géo](https://geo.api.gouv.fr) | 300 largest communes: INSEE code, region, population, coordinates | open, no key | monthly |
| [Open-Meteo](https://open-meteo.com) | daily weather code, temperature, rain, sunshine, wind (yesterday + 7 days) | open, no key | daily |
| [OpenAgenda](https://public.opendatasoft.com/explore/dataset/evenements-publics-openagenda/) | public events of the next 14 days | open, no key | daily |
| [TMDB](https://www.themoviedb.org) | 12,085 US/UK movies 2010–2026 (via MongoDB) + official daily list of adult titles | token / open export | daily |
| DeepSeek (LLM) | mood labels of movies | API key | manual |

## 🚀 How to run

Requirements: Docker Desktop. On Windows, use PowerShell, from the repository folder.
Everything (warehouse, Airflow + dbt, MongoDB, demo app) is in **one** `compose.yml`.

1. Create your settings: `copy .env.example .env`, then replace every `replace_me`
   (passwords, TMDB token, LLM key).
2. Start everything: `docker compose up -d --build`
3. Load the labeled movie snapshot into the warehouse (once):
   ```
   docker compose cp movie_data\bronze_movies.dump warehouse:/tmp/bronze_movies.dump
   docker compose exec warehouse psql -U moodflix -d moodflix -c "CREATE SCHEMA IF NOT EXISTS bronze"
   docker compose exec warehouse pg_restore --single-transaction --no-owner --no-privileges -U moodflix -d moodflix /tmp/bronze_movies.dump
   ```
4. Open Airflow at http://localhost:8080, activate `moodflix_daily` and trigger it
   (first time: **Trigger with config** `{"past_days": 31}` to get 30 days of weather history).
5. Optionally trigger `label_movies_llm` (second mood pass with the LLM), then
   `moodflix_daily` again (or `docker compose exec airflow dbt build --project-dir /opt/airflow/dbt`).
6. Open the demo at http://localhost:8090.

| Service | Address |
|---|---|
| Airflow | http://localhost:8080 (no login, local mode) |
| Demo web app | http://localhost:8090 |
| Mongo Express | http://localhost:8082 (`WEB_USER` / `WEB_PASSWORD`) |
| Warehouse (PostgreSQL) | `localhost:5433` (`WAREHOUSE_USER` / `WAREHOUSE_DB`) |

Stop with `docker compose stop` (data kept). Details of the movie pipeline (MongoDB import,
historical labeling): [README_movies.md](README_movies.md).

**Parameters:** `TOP_N_CITIES` (`.env`), `events_horizon_days`, `weather_past_days`
(Airflow variables), simulation and LLM gate (dbt vars in `dbt/dbt_project.yml`).
**Idempotency:** the DAG can be re-run for the same day without duplicates
(`max_active_runs=1`, delete + insert per run date, movies keyed by TMDB id,
incremental dbt models with unique keys).

## 🎬 Demo web app

http://localhost:8090: the browser asks for your location and MoodFlix takes the nearest
of the 300 cities (or you pick your city in the list). Today's weather of that city is shown
as an **animated background** (sun and rays, drifting clouds, rain drops on a grey sky,
lightning, snowflakes, fog) with one line: temperatures, rain, sunshine, wind and the city
mood, so you can decide to go **with** your city's mood or **against** it.
Choose one of the 4 options; for
"Keep my mood" / "Change my mood", describe how you feel and the LLM reads your mood.
The app shows 5 movies, a city to visit and the upcoming events of both cities with their
sarcastic punchline. It reads the gold tables with the same rules as `fact_recommendation`
and writes nothing (the fact table holds the simulated request history).

## ✅ Data quality & tests

* Airflow **quality checks** before loading: expected counts, no duplicates, valid codes,
  plausible values (temperatures, rain, sunshine, wind), coordinates inside France.
* **104 dbt tests**: keys unique / not null, accepted values, relationships between facts
  and dimensions, and custom tests (no adult movie recommended, recommended movie mood =
  target mood, a movie row has no city and vice versa).
* Findings that changed the design (details in the pipeline READMEs):
  overseas communes slipping through the first filter, the daily WMO code describing the
  worst hour of the day (a 0 mm shower made the whole day "rain": we now use hourly codes), 2,087 adult titles in the movie catalogue, 22 % professional events,
  40 % of movies labeled `unknown` by the first labeler.

## 📊 Results

7 analytical questions on real data: [analysis/RESULTS.md](analysis/RESULTS.md)
(queries: [analysis/queries.sql](analysis/queries.sql)). Highlights on 28/11/2026:

* 9 cities out of 10 were JOYFUL; only Brittany and Normandy stayed melancholic.
* Over 30 days, Perpignan was the happiest large city (77 % joyful days), Dijon the gloomiest.
* For a sunny week, go to Provence: Draguignan and Marseille combine 7 sunny days and 50+ events.
* 17 % of the movie catalogue was pornographic; the LLM pass raised recommendable movies
  from 7,171 to 9,057.

## 📸 Screenshots

| Daily DAG `moodflix_daily` (5 task groups, then dbt build) | Demo web app |
|---|---|
| ![moodflix_daily](docs/screenshots/airflow_moodflix_daily.png) | ![demo](docs/screenshots/demo.png) |

## 📚 Documentation

| Part | README |
|---|---|
| Weather & cities pipeline | [README_weather.md](README_weather.md) |
| Events pipeline (and punchlines) | [README_events.md](README_events.md) |
| Star schema, movie cleaning, LLM labels, simulation | [README_star_schema.md](README_star_schema.md) |
| Movie pipeline (TMDB, MongoDB, daily movies, labeling) | [README_movies.md](README_movies.md) |
| Analytical queries and results | [analysis/RESULTS.md](analysis/RESULTS.md) |
| Model documentation | `dbt/models/**/schema.yml` |

## 🛠️ Tech stack

🐍 Python · 🌬️ Apache Airflow 3 · 🧱 dbt · 🐘 PostgreSQL 16 · 🍃 MongoDB · 🐳 Docker · ⚡ FastAPI ·
🤖 DeepSeek LLM · 🐙 Git & GitHub

## Team

Salma Kattabi and Gao Quanleyi.

* **Salma Kattabi:** cities, weather and events pipelines, warehouse (bronze / silver / gold),
  dbt models and tests, movie cleaning and second labeling pass, star schema, simulation,
  analytical queries.
* **Gao Quanleyi:** movie pipeline (TMDB extraction, MongoDB, first mood labeling, daily
  movie tasks, labeled movie snapshot), single daily DAG and single Docker Compose,
  demo web app.

Contribution percentages and the AI conversations used are listed in the report.
