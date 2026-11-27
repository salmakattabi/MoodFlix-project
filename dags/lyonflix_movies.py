"""Daily incremental TMDB imports into the existing LyonFlix movies collection."""
from datetime import timedelta

import hashlib
import json
import os
from pathlib import Path

import pendulum
from airflow.sdk import DAG, get_current_context
from airflow.providers.standard.operators.python import PythonOperator
from airflow.timetables.interval import CronDataIntervalTimetable


def batch_path(stage):
    run_id = get_current_context()["dag_run"].run_id
    key = hashlib.sha256(run_id.encode()).hexdigest()
    return Path("/opt/airflow/movie_batches") / key / (stage + ".json")


def save_rows(stage, rows):
    from tmdb_client import atomic_json

    atomic_json(batch_path(stage), rows)


def mongo_client():
    from pymongo import MongoClient
    return MongoClient(os.environ["MOVIES_MONGO_HOST"], username=os.environ["MONGO_USER"],
                       password=os.environ["MONGO_PASSWORD"], authSource="admin")


def fetch_movies():
    from datetime import date

    from tmdb_movies import discover_window, normalize
    from tmdb_client import Client, load_token, valid_id

    context = get_current_context()
    # Manual triggers may replay one specific release day.
    requested = (context["dag_run"].conf or {}).get("release_date")
    day = date.fromisoformat(requested) if requested else context["data_interval_start"].date()
    api = Client(load_token())
    candidates = discover_window(api, day, day)
    ids = set()
    for record in candidates:
        if not valid_id(record.get("id")):
            raise ValueError(f"Invalid TMDB identifier on {day}")
        ids.add(int(record["id"]))

    rows = []
    for identifier in sorted(ids):
        detail = api.get(f"movie/{identifier}", language="en-US")
        row, reason = normalize(detail, day, day, {"US", "GB"})
        if reason == "invalid_movie_id":
            raise ValueError(f"Invalid movie detail for {identifier}")
        if row is None:
            continue
        if row["tmdb_id"] != identifier or not row["title"].strip():
            raise ValueError(f"Invalid movie detail for {identifier}")
        row["genres"] = json.loads(row.pop("genres_json"))
        row["overview"] = row["overview"] or None
        rows.append(row)
    save_rows("fetched", rows)
    return {"release_date": day.isoformat(), "discovered": len(ids), "accepted": len(rows)}


def label_batch():
    from label_movies import classify

    rows = json.loads(batch_path("fetched").read_text(encoding="utf-8"))
    with mongo_client() as client:
        movies = client[os.environ.get("MOVIES_MONGO_DATABASE", "lyonflix")]["movies"]
        ids = [row["tmdb_id"] for row in rows]
        existing_ids = set(movies.distinct("tmdb_id", {"tmdb_id": {"$in": ids}}))
    new_rows = [row for row in rows if row["tmdb_id"] not in existing_ids]
    for row in new_rows:
        row["mood"] = classify(row["genres"], row["overview"] or "")
    save_rows("labeled", new_rows)


def store_movies(batch):
    from pymongo import UpdateOne

    rows = json.loads(batch_path("labeled").read_text(encoding="utf-8"))
    operations = [UpdateOne({"tmdb_id": row["tmdb_id"]}, {"$setOnInsert": row}, upsert=True) for row in rows]
    with mongo_client() as client:
        movies = client[os.environ.get("MOVIES_MONGO_DATABASE", "lyonflix")]["movies"]
        movies.create_index("tmdb_id", unique=True)
        result = movies.bulk_write(operations) if operations else None
    inserted = result.upserted_count if result else 0
    return {**batch, "inserted": inserted, "skipped_existing": batch["accepted"] - inserted}


def load_movies_to_postgres(batch):
    import psycopg2
    from psycopg2.extras import Json, execute_values
    from label_movies import MOODS

    with mongo_client() as mongo:
        movies = mongo[os.environ.get("MOVIES_MONGO_DATABASE", "lyonflix")]["movies"]
        with psycopg2.connect(connect_timeout=15) as pg, pg.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS bronze")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS bronze.movies (
                    tmdb_id bigint PRIMARY KEY, title text NOT NULL, release_date date,
                    runtime_minutes integer, tmdb_rating double precision, vote_count bigint,
                    genres jsonb, overview text, source_document jsonb NOT NULL
                )
            """)
            cur.execute("SELECT EXISTS (SELECT 1 FROM bronze.movies)")
            empty_table = not cur.fetchone()[0]
            full_load = (get_current_context()["dag_run"].conf or {}).get("full_load") is True
            full_load = full_load or empty_table
            query = {"mood": {"$in": sorted(MOODS)}}
            if not full_load:
                query["release_date"] = batch["release_date"]
            sql = """
                INSERT INTO bronze.movies
                    (tmdb_id,title,release_date,runtime_minutes,tmdb_rating,vote_count,
                     genres,overview,source_document) VALUES %s
                ON CONFLICT (tmdb_id) DO NOTHING
            """
            def rows():
                from bson import json_util
                for movie in movies.find(query, {"_id": 0}):
                    yield (movie["tmdb_id"], movie["title"], movie.get("release_date") or None,
                           movie.get("runtime_minutes"), movie.get("tmdb_rating"),
                           movie.get("vote_count"), Json(movie.get("genres")), movie.get("overview"),
                           Json(movie, dumps=json_util.dumps))

            execute_values(cur, sql, rows(), page_size=500)
    return {"mode": "full" if full_load else "daily", "release_date": batch["release_date"]}


# Replay daily releases after the historical export ends.
with DAG(
    dag_id="lyonflix_movies",
    start_date=pendulum.datetime(2026, 10, 1, tz="UTC"),
    schedule=CronDataIntervalTimetable("0 0 * * *", timezone="UTC"),
    catchup=True,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
) as dag:

    fetch = PythonOperator(task_id="fetch_movies", python_callable=fetch_movies)
    label = PythonOperator(task_id="label_movies", python_callable=label_batch)
    store = PythonOperator(task_id="update_movies", python_callable=store_movies,
                           op_kwargs={"batch": fetch.output})
    load = PythonOperator(task_id="load_movies_to_postgres", python_callable=load_movies_to_postgres,
                          op_kwargs={"batch": store.output})
    fetch >> label >> store >> load
