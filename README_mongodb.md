# Local movie database

Requirements: Docker Desktop and Python 3.10 or newer.

1. Copy `.env.example` to `.env` and set your own passwords. Never commit `.env`.
2. Start Docker Desktop, then run these commands from the repository root:

```sh
docker compose up -d
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python import_movies.py
```

On Windows, activate with `.venv\Scripts\activate` instead.

The importer reads the exported CSV when available, otherwise the repository's
`movie_data/tmdb_us_uk_2010-01-01_2026-09-30.csv.gz`. Use `--csv PATH` for another location.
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
