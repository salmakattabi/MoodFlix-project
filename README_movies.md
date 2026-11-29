# Movie pipeline (TMDB → MongoDB → warehouse)

Requirements: Docker Desktop and Python 3.10 or newer.

1. Create a local `.env` from `.env.example` (MONGO_USER, MONGO_PASSWORD, WEB_USER, WEB_PASSWORD...). Never commit `.env`.
2. Start Docker Desktop, then run these commands from the repository root:

```sh
docker compose up -d mongo mongo-express
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python import_movies.py
```

On Windows, activate with `.venv\Scripts\activate` instead.

The historical CSV is `movie_data/tmdb_us_uk_2010-01-01_2026-09-30.csv.gz`. Use `--csv PATH` for another CSV or gzip file.
It imports 100 movies by default. To import all movies:

```sh
python import_movies.py --limit 0
```

Open http://localhost:8082 and sign in using `WEB_USER` and `WEB_PASSWORD`.
The movies are in database `lyonflix`, collection `movies`.
The MongoDB port on the host is 27019; it must be available.

Imports use a unique `tmdb_id` index and upserts, so reruns do not duplicate movies.
Numeric fields and genre arrays are converted, missing values become null, and
imported source fields are read back and verified. Mood labels are not generated.

Each teammate has an independent local database. GitHub does not synchronize it.
MongoDB credentials are initialized only when the data volume is first created.
Stopping containers preserves volumes; `docker compose down -v` deletes the data.

## Daily TMDB movie updates with Airflow

The movie branch is the task group `movies` of the daily DAG `moodflix_daily`
(code in `movie_data/tmdb/movie_tasks.py`), started by the project's single `compose.yml`.
Set `TMDB_READ_ACCESS_TOKEN`, `MONGO_*` and `LLM_*` in the root `.env`
(the token can also be put in `movie_data/tmdb/.env`). Keep both files local.

Every day at 06:00 UTC the group takes the movies released the previous UTC day:
`fetch_movies` discovers all pages, checks US/GB production country, validates
movie IDs and titles; `label_movies` gives a mood to the new movies only (LLM);
`store_movies` upserts them into MongoDB (unique `tmdb_id`); `load_bronze` copies them
into `bronze.movies` of the warehouse. An empty table receives all MongoDB movies with
valid mood labels; later runs insert the missing movies of the processed release date.
Run-specific JSON batches are kept in a Docker volume for task retries.

Manual options (Trigger DAG with config): `{"release_date":"2026-10-01"}` to process
another release day, `{"full_load":true}` to insert missing movies across all dates.
The manual DAG `movies_replay` runs only the movie steps for one release day.

## Restore the labeled movie dataset

The PostgreSQL 16 archive `movie_data/bronze_movies.dump` contains 12,085 labeled movies,
including 4,849 labeled `unknown`. Use it once to initialize a fresh warehouse (the
restore creates `bronze.movies`). From the repository root (PowerShell):

```
docker compose up -d warehouse
docker compose cp movie_data\bronze_movies.dump warehouse:/tmp/bronze_movies.dump
docker compose exec warehouse psql -U moodflix -d moodflix -c "CREATE SCHEMA IF NOT EXISTS bronze"
docker compose exec warehouse pg_restore --single-transaction --no-owner --no-privileges -U moodflix -d moodflix /tmp/bronze_movies.dump
```

`SELECT count(*) FROM bronze.movies;` should return 12,085 right after restoring.
Adult titles are removed later by dbt (see README_star_schema.md).

## Label the historical cohort in MongoDB

After importing the full CSV with `python import_movies.py --limit 0`, run
`python label_movies.py` with the MongoDB and LLM settings listed above.
It selects the newest 12,000 movies released from 2016 through 2026 inclusive,
breaking date ties by ascending TMDB ID. Existing valid labels count toward
12,000. Each new label is saved immediately; rerun after an interruption.
The selection uses the movies available when the script starts. Other records
are kept. The daily DAG uses the classifier independently. Its PostgreSQL
full load imports all valid labels, including records outside this cohort.
