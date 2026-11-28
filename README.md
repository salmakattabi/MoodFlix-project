# MoodFlix

[简体中文](README.zh-CN.md)

## About

MoodFlix recommends films and a destination city using the weather in a demo user's home city or a mood described by the user.

## Run locally

Open Docker Desktop and run the following from this directory. Add `--build` on the first launch or after editing the image. Use `docker compose stop` to stop the services and keep their data.

```bash
docker compose up -d
```

[Recommendation demo](http://localhost:8090) · [Airflow](http://localhost:8084) · [Mongo Express](http://localhost:8082)

## First-time configuration

Create a local `.env` in this directory. The table lists the settings by service. Use URL-safe passwords for values embedded in connection strings, or percent-encode them when building the URI.

| Service | Variables |
|---|---|
| MongoDB | `MONGO_USER`, `MONGO_PASSWORD`, `WEB_USER`, `WEB_PASSWORD` |
| PostgreSQL | `MOVIES_PGDATABASE`, `MOVIES_PGUSER`, `MOVIES_PGPASSWORD` |
| Warehouse | `WAREHOUSE_DB`, `WAREHOUSE_USER`, `WAREHOUSE_PASSWORD`, `WAREHOUSE_URI` |
| Airflow | `AIRFLOW_DB_USER`, `AIRFLOW_DB_PASSWORD`, `AIRFLOW_DB_NAME`, `TOP_N_CITIES` |
| LLM | `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY` |

Match the warehouse credentials to PostgreSQL and point the URI to `movies-postgres:5432`. Set `TMDB_READ_ACCESS_TOKEN` in `movie_data/tmdb/.env`. Keep both `.env` files local.

## Initialize a fresh warehouse

After PostgreSQL is ready, restore the included snapshot into a database without `bronze.movies`. It contains 12,085 labeled movies, including `UNKNOWN`. Then enable `lyonflix_daily` and trigger it once in Airflow. This fetches current city and weather data, imports the movie batch, and builds the warehouse with dbt.

```bash
docker compose up -d movies-postgres
docker compose exec -T movies-postgres sh -ec '
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE SCHEMA IF NOT EXISTS bronze"
  pg_restore --single-transaction --no-owner --no-privileges -U "$POSTGRES_USER" -d "$POSTGRES_DB"
' < movie_data/bronze_movies.dump
```

## Pipeline and data model

Airflow runs at 06:00 UTC every day. API Géo loads the 300 most populated cities in metropolitan France by default. Open-Meteo then supplies eight days of weather per city. In parallel, TMDB supplies releases from the previous UTC day, which are labeled and stored in MongoDB before loading into PostgreSQL. After both branches succeed, dbt builds Silver and Gold and runs data tests. A manual trigger can override the movie date with `{"release_date":"2026-10-04"}`. Historical gaps require explicit replays.

```mermaid
flowchart LR
    Cities --> Weather --> dbt
    Cities --> Events --> dbt
    Movies --> MongoDB --> Bronze --> dbt
    dbt --> Silver
    dbt --> Gold
```

[Star schema](docs/diagrams/moodflix_star_schema_2026-11-26.jpg) · [Airflow graph](docs/diagrams/lyonflix_daily.dot)

## Try a recommendation

Select a demo user and follow the city's weather mood, choose its opposite, or describe how you feel. The third mode sends the submitted sentence to the configured LLM to classify it as `JOYFUL`, `CALM`, `TENSE`, `MELANCHOLIC`, or `UNKNOWN`. A recognized mood can return up to three movies and one other city. Each returned item is stored in `gold.fact_recommendation` under its request ID.

## Project layout

`dags/` contains orchestration and ingestion, `dbt/` the warehouse models and tests, `web/` the demo and API, `movie_data/` film data and TMDB code, `docker/airflow/` the runtime image, and `docs/` assignment requirements and diagrams.

[Project handover](PROJECT_STATUS.md) · [Project 2 requirements](docs/assignment/project2-insa.pdf)

OpenAgenda events are collected daily for the selected cities. The shared dbt build publishes upcoming in-person events in `gold.city_events_upcoming`. The default collection horizon is 14 days and can be changed with the Airflow variable `events_horizon_days`.
