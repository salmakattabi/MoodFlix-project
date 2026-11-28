"""
DAG: ingest_tmdb_adult_list
---------------------------
Source  : TMDB daily ID export of ADULT movies (files.tmdb.org, no key):
          adult_movie_ids_MM_DD_YYYY.json.gz, one JSON object per line,
          published every day around 08:00 UTC, kept 3 months by TMDB.
Target  : warehouse.bronze.tmdb_adult_ids (full snapshot, replaced at each run)
Schedule: every day at 08:30 UTC
Why     : the movie pipeline downloads TMDB with include_adult=true; dbt uses this
          OFFICIAL list (plus a keyword safety net) to remove adult titles from dim_movie.

Steps: create_bronze_table -> download_list -> quality_check -> load_bronze -> dbt_build
"""
from __future__ import annotations

import gzip
import io
import json
from datetime import date, datetime, timedelta

import requests
from airflow.sdk import dag, get_current_context, task
from airflow.providers.postgres.hooks.postgres import PostgresHook
from airflow.providers.standard.operators.bash import BashOperator

EXPORT_URL = "https://files.tmdb.org/p/exports/adult_movie_ids_{day:%m_%d_%Y}.json.gz"
WAREHOUSE_CONN_ID = "warehouse"
DBT_PROJECT_DIR = "/opt/airflow/dbt"
DAYS_BACK = 3                 # if today's file is not published yet, take a recent one
MIN_EXPECTED_IDS = 100_000    # 146,403 on 28/11/2026: far fewer means a broken file


# ---------------------------------------------------------------------------
# Pure Python helpers (no Airflow inside -> easy to test)
# ---------------------------------------------------------------------------
def parse_export(raw_gz: bytes) -> list[dict]:
    """One JSON object per line -> [{'tmdb_id': .., 'original_title': ..}, ...]"""
    rows = []
    for line in gzip.decompress(raw_gz).decode("utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        rows.append({"tmdb_id": obj.get("id"), "original_title": obj.get("original_title"),
                     "adult": obj.get("adult")})
    return rows


def check_list(rows: list[dict]) -> None:
    errors = []
    if len(rows) < MIN_EXPECTED_IDS:
        errors.append(f"only {len(rows)} ids (expected >= {MIN_EXPECTED_IDS})")
    bad_ids = sum(1 for r in rows if not isinstance(r["tmdb_id"], int) or r["tmdb_id"] <= 0)
    if bad_ids:
        errors.append(f"{bad_ids} invalid ids")
    not_adult = sum(1 for r in rows if r["adult"] is not True)
    if not_adult:
        errors.append(f"{not_adult} lines not flagged adult")
    ids = [r["tmdb_id"] for r in rows]
    if len(ids) != len(set(ids)):
        errors.append("duplicate ids")
    if errors:
        raise ValueError("Quality check failed: " + "; ".join(errors))


# ---------------------------------------------------------------------------
# DAG
# ---------------------------------------------------------------------------
@dag(
    dag_id="ingest_tmdb_adult_list",
    schedule="30 8 * * *",                # every day at 08:30 UTC (file ready ~08:00 UTC)
    start_date=datetime(2026, 11, 28),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=10)},
    tags=["moodflix", "bronze", "movies", "safety"],
    doc_md=__doc__,
)
def ingest_tmdb_adult_list():

    @task
    def create_bronze_table() -> None:
        PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID).run("""
            CREATE SCHEMA IF NOT EXISTS bronze;
            CREATE TABLE IF NOT EXISTS bronze.tmdb_adult_ids (
                tmdb_id         BIGINT      PRIMARY KEY,
                original_title  TEXT,
                list_date       DATE        NOT NULL,   -- date of the TMDB file
                loaded_at       TIMESTAMPTZ NOT NULL DEFAULT now()
            );
        """)

    @task
    def download_list() -> dict:
        ctx = get_current_context()
        run_day = (ctx.get("logical_date") or ctx["dag_run"].run_after).date()
        for back in range(DAYS_BACK + 1):
            day = run_day - timedelta(days=back)
            url = EXPORT_URL.format(day=day)
            r = requests.get(url, timeout=300)
            if r.status_code == 200:
                rows = parse_export(r.content)
                print(f"{url}: {len(rows)} adult movie ids")
                return {"list_date": day.isoformat(), "rows": rows}
            print(f"not available yet: {url} (HTTP {r.status_code})")
        raise ValueError(f"No TMDB adult list found for the last {DAYS_BACK + 1} days")

    @task
    def quality_check(data: dict) -> dict:
        check_list(data["rows"])
        print(f"Quality check passed: {len(data['rows'])} ids")
        return data

    @task
    def load_bronze(data: dict) -> None:
        # full snapshot: replace the whole table in ONE transaction (idempotent)
        buf = io.StringIO()
        for r in data["rows"]:
            title = (r["original_title"] or "").replace("\\", "\\\\").replace("\t", " ").replace("\n", " ")
            buf.write(f"{r['tmdb_id']}\t{title}\t{data['list_date']}\n")
        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        conn = hook.get_conn()
        with conn, conn.cursor() as cur:
            cur.execute("DELETE FROM bronze.tmdb_adult_ids")
            sql = "COPY bronze.tmdb_adult_ids (tmdb_id, original_title, list_date) FROM STDIN"
            if hasattr(cur, "copy"):                    # psycopg 3
                with cur.copy(sql) as copy:
                    copy.write(buf.getvalue())
            else:                                       # psycopg2
                buf.seek(0)
                cur.copy_expert(sql, buf)
        print(f"Loaded {len(data['rows'])} ids into bronze.tmdb_adult_ids ({data['list_date']})")

    created = create_bronze_table()
    data = download_list()
    created >> data
    loaded = load_bronze(quality_check(data))

    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=f"dbt build --project-dir {DBT_PROJECT_DIR} --profiles-dir {DBT_PROJECT_DIR}",
    )
    loaded >> dbt_build


ingest_tmdb_adult_list()
