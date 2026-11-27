# Local movie database

Requirements: Docker Desktop and Python 3.10 or newer.

1. Create a local `.env` with MONGO_USER, MONGO_PASSWORD, WEB_USER, WEB_PASSWORD and MOVIES_PGPASSWORD. Never commit `.env`.
2. Start Docker Desktop, then run these commands from the repository root:

```sh
docker compose up -d
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python import_movies.py
```

On Windows, activate with `.venv\Scripts\activate` instead.

The historical CSV is in `movie_data/tmdb/output/`. Use `--csv PATH` for another CSV or gzip file.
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

From the lyonFlix directory, configure MONGO_USER and MONGO_PASSWORD in .env
and set LLM_MODEL, LLM_BASE_URL, LLM_API_KEY and MOVIES_PGPASSWORD in .env, plus TMDB_READ_ACCESS_TOKEN in movie_data/tmdb/.env. Keep both files local.
The existing CSV covers releases through 2026-09-30. To seed that history,
use the full import above. Enable the daily branch with:

```sh
docker compose -f compose.yml -f compose.movies-airflow.yml up -d --build movies-postgres movies-airflow
docker compose -f compose.yml -f compose.movies-airflow.yml exec movies-airflow airflow dags unpause lyonflix_movies
```

Wait for Airflow startup and DAG discovery before unpausing. The local Airflow UI
is at http://localhost:8083. See the movies-airflow container log for standalone
login details. Once enabled, Airflow fills missing UTC release days starting
2026-10-01, one run at a time. Each run discovers all pages, checks US/GB
production country, validates movie IDs and titles, then skips IDs already present in lyonflix.movies. Only new movies receive a mood and are inserted. Run-specific JSON batches
are retained in the Airflow volume for task retries. Task output
reports discovered, accepted, inserted and skipped_existing counts. For a replay, trigger
the DAG with JSON configuration `{"release_date":"2026-10-01"}`.
This tracks release dates. Replay a release day to pick up late catalog additions. The team warehouse can consume
this MongoDB collection in its Postgres Bronze ingestion task.

After update_movies succeeds, load_movies_to_postgres copies the movies into
bronze.movies in database lyonflix. An empty table receives all MongoDB movies with valid mood labels; subsequent runs insert missing movies for the processed release date.
Use {"full_load":true} as the manual trigger configuration to insert missing movies across all dates.
For a shared warehouse set MOVIES_PGHOST, MOVIES_PGPORT, MOVIES_PGDATABASE,
MOVIES_PGUSER and MOVIES_PGPASSWORD, and omit movies-postgres from the startup
command. The database must exist and the user must be able to create the bronze
schema and write its movies table.
