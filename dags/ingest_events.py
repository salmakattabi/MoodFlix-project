"""
DAG: ingest_events
------------------
Source  : OpenAgenda public events, published as open data on OpenDataSoft
          (dataset "evenements-publics-openagenda", no API key)
Target  : warehouse.bronze.events_raw
Schedule: every day at 06:30 UTC (after ingest_weather)

Steps:
  1. create_bronze_table : create the table if it doesn't exist
  2. read_cities         : the cities of the latest ingest_cities load
  3. fetch_events        : ONE export call = every event in France that is
                           still running today or starts in the next N days
  4. quality_check       : stop the pipeline if the data looks wrong,
                           then keep only the events of our cities
  5. load_bronze         : 1 row per event per fetch day, raw JSON kept as-is
                           (idempotent: re-running the same day replaces rows)
  6. dbt_build           : rebuild the dbt models (events + weather) and run tests
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from datetime import date, datetime, timedelta

import requests
from airflow.sdk import Variable, dag, get_current_context, task
from airflow.providers.postgres.hooks.postgres import PostgresHook
from airflow.providers.standard.operators.bash import BashOperator

EXPORT_URL = ("https://public.opendatasoft.com/api/explore/v2.1/catalog/datasets/"
              "evenements-publics-openagenda/exports/json")
WAREHOUSE_CONN_ID = "warehouse"
DBT_PROJECT_DIR = "/opt/airflow/dbt"

MAX_DISTANCE_KM = 25          # an event must be within 25 km of its city centre
MAX_INVALID_SHARE = 0.10      # more than 10 % broken events -> the source has a problem


# ---------------------------------------------------------------------------
# Pure Python helpers (no Airflow inside -> easy to test)
# ---------------------------------------------------------------------------
def normalize_name(name: str | None) -> str:
    """'Saint-Étienne' -> 'saint etienne' (to match city names without accents/dashes)."""
    if not name:
        return ""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = re.sub(r"[-'’\s]+", " ", text)
    return text.strip()


def build_where(run_day: date, horizon_days: int) -> str:
    """Events in France still running on run_day or starting within the horizon."""
    end_day = run_day + timedelta(days=horizon_days)
    return (f'location_countrycode="FR" '
            f'and lastdate_end >= "{run_day.isoformat()}" '
            f'and firstdate_begin < "{end_day.isoformat()}"')


def parse_json_text(value):
    """Some fields (status, timings...) are JSON stored as text."""
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def distance_km(lat1, lon1, lat2, lon2) -> float:
    """Great-circle distance (haversine)."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def match_city(event: dict, codes: set[str], names: dict[str, str]) -> str | None:
    """INSEE code of our city for this event, or None.
    1) location_insee if it is one of our cities
    2) otherwise (INSEE missing, ~3 % in Paris) the normalized city name"""
    insee = event.get("location_insee")
    if insee in codes:
        return insee
    if not insee:
        return names.get(normalize_name(event.get("location_city")))
    return None


def invalid_reason(event: dict) -> str | None:
    """Why an event cannot be used (None = valid)."""
    if not event.get("uid"):
        return "missing uid"
    if not (event.get("title_fr") or "").strip():
        return "missing title"
    begin, end = event.get("firstdate_begin"), event.get("lastdate_end")
    if not begin or not end:
        return "missing dates"
    if begin > end:                              # ISO strings compare chronologically
        return "first date after last date"
    coords = event.get("location_coordinates") or {}
    if coords.get("lat") is None or coords.get("lon") is None:
        return "missing coordinates"
    status = parse_json_text(event.get("status"))
    if not isinstance(status, dict) or "id" not in status:
        return "unreadable status"
    return None


def check_and_filter(events: list[dict], centres: dict[str, tuple[float, float]],
                     names: dict[str, str]) -> list[dict]:
    """Quality checks on the whole export, then keep the valid events of our cities.
    centres = {insee_code: (lat, lon)} of our cities, names = {normalized name: insee_code}"""
    codes = set(centres)
    if not events:
        raise ValueError("Quality check failed: the export returned 0 events")

    uids = [e.get("uid") for e in events]
    if len(uids) != len(set(uids)):
        raise ValueError("Quality check failed: duplicate event uid in the export")

    reasons: dict[str, int] = {}
    kept, too_far = [], 0
    for e in events:
        reason = invalid_reason(e)
        if reason:
            reasons[reason] = reasons.get(reason, 0) + 1
            continue
        insee = match_city(e, codes, names)
        if not insee:
            continue                     # another city (or overseas): out of scope, not an error
        lat, lon = e["location_coordinates"]["lat"], e["location_coordinates"]["lon"]
        if distance_km(lat, lon, *centres[insee]) > MAX_DISTANCE_KM:
            too_far += 1                 # wrong match (same name elsewhere) or swapped coordinates
            continue
        kept.append({"event_uid": str(e["uid"]), "insee_code": insee, "payload": e})

    invalid = sum(reasons.values())
    print(f"{len(events)} events received, {invalid} invalid {reasons}, "
          f"{too_far} dropped (> {MAX_DISTANCE_KM} km from the city), "
          f"{len(kept)} kept in our {len(codes)} cities")
    if invalid / len(events) > MAX_INVALID_SHARE:
        raise ValueError(f"Quality check failed: {invalid}/{len(events)} invalid events {reasons}")
    if not kept:
        raise ValueError("Quality check failed: no valid event in our cities")
    return kept


# ---------------------------------------------------------------------------
# DAG
# ---------------------------------------------------------------------------
@dag(
    dag_id="ingest_events",
    schedule="30 6 * * *",                # every day at 06:30 UTC
    start_date=datetime(2026, 11, 28),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=2)},
    tags=["moodflix", "bronze", "events"],
    doc_md=__doc__,
)
def ingest_events():

    @task
    def create_bronze_table() -> None:
        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        hook.run("""
            CREATE SCHEMA IF NOT EXISTS bronze;
            CREATE TABLE IF NOT EXISTS bronze.events_raw (
                fetch_date   DATE        NOT NULL,   -- day the export was downloaded
                event_uid    TEXT        NOT NULL,   -- OpenAgenda uid
                insee_code   TEXT        NOT NULL,   -- our city (matched in Python)
                payload      JSONB       NOT NULL,   -- raw record from the API
                fetched_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (fetch_date, event_uid)
            );
        """)

    @task
    def read_cities() -> dict:
        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        rows = hook.get_records("""
            SELECT insee_code, payload->>'nom',
                   (payload->'centre'->'coordinates'->>1)::float AS lat,   -- [lon, lat] !
                   (payload->'centre'->'coordinates'->>0)::float AS lon
            FROM bronze.cities_raw
            WHERE ingestion_date = (SELECT MAX(ingestion_date) FROM bronze.cities_raw)
        """)
        if not rows:
            raise ValueError("No cities in bronze.cities_raw: run the DAG ingest_cities first")
        print(f"{len(rows)} cities read from bronze.cities_raw")
        return {"centres": {r[0]: (r[2], r[3]) for r in rows},
                "names": {normalize_name(r[1]): r[0] for r in rows}}

    @task
    def fetch_events() -> list[dict]:
        ctx = get_current_context()
        run_day = (ctx.get("logical_date") or ctx["dag_run"].run_after).date()
        horizon = int(Variable.get("events_horizon_days", default=14))
        where = build_where(run_day, horizon)
        print(f"Export filter: {where}")
        response = requests.get(EXPORT_URL, params={"where": where, "lang": "fr"}, timeout=300)
        response.raise_for_status()
        events = response.json()
        print(f"Received {len(events)} events")
        return events

    @task
    def quality_check(events: list[dict], cities: dict) -> list[dict]:
        centres = {code: tuple(latlon) for code, latlon in cities["centres"].items()}
        return check_and_filter(events, centres, cities["names"])

    @task
    def load_bronze(rows: list[dict]) -> None:
        ctx = get_current_context()
        run_date = (ctx.get("logical_date") or ctx["dag_run"].run_after).date()

        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        conn = hook.get_conn()
        with conn, conn.cursor() as cur:            # one transaction
            cur.execute("DELETE FROM bronze.events_raw WHERE fetch_date = %s", (run_date,))
            cur.executemany(
                """INSERT INTO bronze.events_raw (fetch_date, event_uid, insee_code, payload)
                   VALUES (%s, %s, %s, %s)""",
                [(run_date, r["event_uid"], r["insee_code"], json.dumps(r["payload"])) for r in rows],
            )
        print(f"Loaded {len(rows)} events into bronze.events_raw for {run_date}")

    created = create_bronze_table()
    cities = read_cities()
    created >> cities
    events = fetch_events()
    loaded = load_bronze(quality_check(events, cities))

    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=f"dbt build --project-dir {DBT_PROJECT_DIR} --profiles-dir {DBT_PROJECT_DIR}",
    )
    loaded >> dbt_build


ingest_events()
