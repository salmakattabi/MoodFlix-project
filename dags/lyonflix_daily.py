"""Refresh the shared warehouse daily at 06:00 UTC."""
from datetime import timedelta

import pendulum
from airflow.sdk import DAG, task_group
from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.operators.python import PythonOperator

from ingest_cities import ingest_cities
from ingest_events import ingest_events
from ingest_weather import ingest_weather
from movie_tasks import fetch_movies, label_batch, store_movies, load_movies_to_postgres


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
    dag_id="lyonflix_daily",
    schedule="0 6 * * *",
    start_date=pendulum.datetime(2026, 11, 28, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=2)},
) as dag:
    cities = ingest_cities()
    weather = ingest_weather()
    movies = ingest_movies()
    events = ingest_events()
    refresh = BashOperator(task_id="refresh_warehouse",
                           bash_command="dbt build --project-dir /opt/airflow/dbt")
    cities >> weather
    cities >> events
    [weather, movies, events] >> refresh
