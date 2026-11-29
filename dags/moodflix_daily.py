"""
DAG: moodflix_daily
-------------------
ONE daily DAG for the whole warehouse, every day at 06:00 UTC.

    cities ──> weather ──┐
           └─> events ───┤
    movies ──────────────┼──> refresh_warehouse (dbt build = all models + all tests)
    adult_list ──────────┘

Task groups (one file each):
  cities      dags/ingest_cities.py           API Géo, top N French cities  -> bronze.cities_raw
  weather     dags/ingest_weather.py          Open-Meteo, 1 call            -> bronze.weather_raw
  events      dags/ingest_events.py           OpenAgenda (OpenDataSoft)     -> bronze.events_raw
  movies      movie_data/tmdb/movie_tasks.py  TMDB releases of yesterday -> LLM mood
                                              -> MongoDB -> bronze.movies
  adult_list  dags/ingest_tmdb_adult_list.py  official TMDB adult list      -> bronze.tmdb_adult_ids

dbt runs only if every group succeeded: a failed source never publishes half-updated
gold tables. Every group is idempotent (re-running the same day gives the same rows).

Manual run options (Trigger DAG with config):
  {"past_days": 31}               weather backfill (Open-Meteo allows up to 92)
  {"release_date": "2026-10-04"}  movies released on another day
  {"full_load": true}             copy every labeled MongoDB movie to bronze.movies
"""
from datetime import timedelta

import pendulum
from airflow.sdk import DAG, task_group
from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.operators.python import PythonOperator

from ingest_cities import ingest_cities
from ingest_events import ingest_events
from ingest_tmdb_adult_list import ingest_tmdb_adult_list
from ingest_weather import ingest_weather
from movie_tasks import fetch_movies, label_batch, store_movies, load_movies_to_postgres

DBT_PROJECT_DIR = "/opt/airflow/dbt"


@task_group(group_id="movies")
def ingest_movies():
    fetch = PythonOperator(
        task_id="fetch_movies",
        python_callable=fetch_movies,
        op_kwargs={"default_day": "{{ (dag_run.run_after - macros.timedelta(days=1)).date().isoformat() }}"},
    )
    label = PythonOperator(task_id="label_movies", python_callable=label_batch)
    store = PythonOperator(task_id="store_movies", python_callable=store_movies,
                           op_kwargs={"batch": fetch.output})
    load = PythonOperator(task_id="load_bronze", python_callable=load_movies_to_postgres,
                          op_kwargs={"batch": store.output})
    fetch >> label >> store >> load


with DAG(
    dag_id="moodflix_daily",
    schedule="0 6 * * *",                       # every day at 06:00 UTC
    start_date=pendulum.datetime(2026, 11, 29, tz="UTC"),
    catchup=False,
    max_active_runs=1,                          # one run at a time (no concurrent loads)
    default_args={"retries": 2, "retry_delay": timedelta(minutes=2)},
    tags=["moodflix"],
    doc_md=__doc__,
) as dag:
    cities = ingest_cities()
    weather = ingest_weather()
    events = ingest_events()
    movies = ingest_movies()
    adult_list = ingest_tmdb_adult_list()
    refresh = BashOperator(
        task_id="refresh_warehouse",
        bash_command=f"dbt build --project-dir {DBT_PROJECT_DIR} --profiles-dir {DBT_PROJECT_DIR}",
    )
    cities >> [weather, events]
    [weather, events, movies, adult_list] >> refresh
