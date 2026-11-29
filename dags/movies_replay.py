"""
DAG: movies_replay   (manual)
Replays the movie branch of moodflix_daily for ONE past release day:
Trigger DAG with config {"release_date": "2026-10-04"}, then run moodflix_daily (or dbt build).
"""
from datetime import timedelta

import pendulum
from airflow.sdk import DAG
from airflow.providers.standard.operators.python import PythonOperator
from movie_tasks import fetch_movies, label_batch, store_movies, load_movies_to_postgres


with DAG(
    dag_id="movies_replay",
    start_date=pendulum.datetime(2026, 10, 1, tz="UTC"),
    schedule=None,
    catchup=False,
    tags=["moodflix", "movies"],
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
) as dag:

    fetch = PythonOperator(task_id="fetch_movies", python_callable=fetch_movies,
                           op_kwargs={"default_day": "{{ dag_run.run_after.date().isoformat() }}"})
    label = PythonOperator(task_id="label_movies", python_callable=label_batch)
    store = PythonOperator(task_id="update_movies", python_callable=store_movies,
                           op_kwargs={"batch": fetch.output})
    load = PythonOperator(task_id="load_movies_to_postgres", python_callable=load_movies_to_postgres,
                          op_kwargs={"batch": store.output})
    fetch >> label >> store >> load
