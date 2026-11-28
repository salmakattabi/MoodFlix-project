# Airflow image + dbt installed in its own virtual environment
# (separate venv = no dependency conflict between Airflow and dbt)
FROM apache/airflow:3.3.2

RUN python -m venv /home/airflow/dbt_venv \
 && /home/airflow/dbt_venv/bin/pip install --no-cache-dir \
        "dbt-core==1.12.7" \
        "dbt-postgres==1.11.0"

# make the "dbt" command available (appended at the end: Airflow's python stays first)
ENV PATH="${PATH}:/home/airflow/dbt_venv/bin"

RUN pip install --no-cache-dir --no-deps "pymongo==4.10.1"

# Give new batch volumes the Airflow user as their owner.
RUN mkdir -p /opt/airflow/movie_batches
