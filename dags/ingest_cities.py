"""
DAG: ingest_cities
------------------
Source  : API Géo (geo.api.gouv.fr) - official list of French communes
Target  : warehouse.bronze.cities_raw
Schedule: monthly (the list of big cities changes very rarely)

Steps:
  1. create_bronze_table : create schema/table if they don't exist
  2. extract_top_cities  : download all communes, keep the N most populated
                           (N = Airflow Variable "top_n_cities", default 300)
  3. quality_check       : stop the pipeline if the data looks wrong
  4. load_bronze         : write the cities in bronze (idempotent: re-running
                           the same day replaces that day's rows, no duplicates)
"""
from __future__ import annotations

import json
from datetime import datetime

import requests
from airflow.sdk import Variable, dag, get_current_context, task
from airflow.providers.postgres.hooks.postgres import PostgresHook

GEO_API_URL = "https://geo.api.gouv.fr/communes"
GEO_API_FIELDS = "nom,code,population,centre,codeDepartement,departement,codeRegion,region"
WAREHOUSE_CONN_ID = "warehouse"

# Metropolitan France (incl. Corsica) bounding box, used by the quality check.
# Overseas departments (codes 97x) are excluded on purpose: see filter below.
LAT_MIN, LAT_MAX = 41.0, 51.5
LON_MIN, LON_MAX = -5.5, 10.0


# ---------------------------------------------------------------------------
# Pure Python helpers (no Airflow inside -> easy to test)
# ---------------------------------------------------------------------------
def select_top_cities(communes: list[dict], top_n: int) -> list[dict]:
    """Keep metropolitan communes with a population, sort by population, take top N."""
    candidates = [
        c for c in communes
        if c.get("population")                                   # population known
        and c.get("centre")                                      # coordinates known
        # metropolitan only: codes '01'-'95', '2A', '2B' have 2 chars,
        # overseas have 3 chars ('971'..'976', '984'..'989')
        and len(str(c.get("codeDepartement", ""))) == 2
        and "arrondissement" not in c.get("nom", "").lower()     # whole cities only
    ]
    candidates.sort(key=lambda c: c["population"], reverse=True)
    top = candidates[:top_n]
    for rank, c in enumerate(top, start=1):
        c["population_rank"] = rank
    return top


def check_cities(cities: list[dict], top_n: int) -> None:
    """Raise an error (= task fails) if the data is not usable."""
    errors = []
    if len(cities) != top_n:
        errors.append(f"expected {top_n} cities, got {len(cities)}")

    codes = [c["code"] for c in cities]
    if len(codes) != len(set(codes)):
        errors.append("duplicate INSEE codes")

    for c in cities:
        # GeoJSON order is [longitude, latitude] -> classic trap
        lon, lat = c["centre"]["coordinates"]
        if not (LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX):
            errors.append(f"{c['nom']}: coordinates outside France ({lat}, {lon})")
        if not isinstance(c["code"], str) or len(c["code"]) != 5:
            errors.append(f"{c['nom']}: bad INSEE code {c['code']!r}")
        if c["population"] <= 0:
            errors.append(f"{c['nom']}: population <= 0")

    if errors:
        raise ValueError("Quality check failed:\n- " + "\n- ".join(errors[:20]))


# ---------------------------------------------------------------------------
# DAG
# ---------------------------------------------------------------------------
@dag(
    dag_id="ingest_cities",
    schedule="@monthly",
    start_date=datetime(2026, 11, 1),
    catchup=False,
    max_active_runs=1,   # one run at a time: avoids two runs creating/loading the same table together
    tags=["moodflix", "bronze", "cities"],
    doc_md=__doc__,
)
def ingest_cities():

    @task
    def create_bronze_table() -> None:
        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        hook.run("""
            CREATE SCHEMA IF NOT EXISTS bronze;
            CREATE TABLE IF NOT EXISTS bronze.cities_raw (
                ingestion_date   DATE        NOT NULL,
                insee_code       TEXT        NOT NULL,
                population_rank  INTEGER     NOT NULL,
                payload          JSONB       NOT NULL,   -- raw record from the API
                ingested_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (ingestion_date, insee_code)
            );
        """)

    @task
    def extract_top_cities() -> list[dict]:
        top_n = int(Variable.get("top_n_cities", default=300))
        response = requests.get(
            GEO_API_URL,
            params={"fields": GEO_API_FIELDS, "format": "json", "type": "commune-actuelle"},
            timeout=120,
        )
        response.raise_for_status()
        communes = response.json()
        print(f"Received {len(communes)} communes from the API Géo")
        top = select_top_cities(communes, top_n)
        print(f"Kept {len(top)} cities. #1 = {top[0]['nom']}, last = {top[-1]['nom']}")
        return top

    @task
    def quality_check(cities: list[dict]) -> list[dict]:
        top_n = int(Variable.get("top_n_cities", default=300))
        check_cities(cities, top_n)
        print(f"Quality check passed for {len(cities)} cities")
        return cities

    @task
    def load_bronze(cities: list[dict]) -> None:
        ctx = get_current_context()
        run_date = (ctx.get("logical_date") or ctx["dag_run"].run_after).date()

        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        conn = hook.get_conn()
        with conn, conn.cursor() as cur:            # one transaction
            # idempotency: remove what this run date already loaded, then insert
            cur.execute("DELETE FROM bronze.cities_raw WHERE ingestion_date = %s", (run_date,))
            cur.executemany(
                """INSERT INTO bronze.cities_raw (ingestion_date, insee_code, population_rank, payload)
                   VALUES (%s, %s, %s, %s)""",
                [(run_date, c["code"], c["population_rank"], json.dumps(c)) for c in cities],
            )
        print(f"Loaded {len(cities)} cities into bronze.cities_raw for {run_date}")

    created = create_bronze_table()
    cities = quality_check(extract_top_cities())
    created >> cities
    load_bronze(cities)


ingest_cities()
