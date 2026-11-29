"""
Task group: weather   (part of the DAG moodflix_daily)
-------------------
Source  : Open-Meteo forecast API (free, no key, non-commercial use)
Target  : warehouse.bronze.weather_raw
Schedule: every day at 06:00 UTC, after the cities group

Steps:
  1. create_bronze_table : create the table if it doesn't exist
  2. read_cities         : take the cities of the latest ingest_cities load
  3. fetch_weather       : ONE API call for all cities (comma-separated lists)
                           -> yesterday + today + 6 days of forecast
                           Backfill: trigger moodflix_daily with config {"past_days": 31}
                           to also get the last 31 days (Open-Meteo allows up to 92)
  4. quality_check       : stop the pipeline if the data looks wrong
  5. load_bronze         : 1 row per city per fetch day, raw JSON kept as-is
                           (idempotent: re-running the same day replaces rows)
Then the DAG runs ONE dbt build for all groups (models + tests).
"""
from __future__ import annotations

import json

import requests
from airflow.sdk import Variable, get_current_context, task, task_group
from airflow.providers.postgres.hooks.postgres import PostgresHook

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
WAREHOUSE_CONN_ID = "warehouse"

DAILY_VARIABLES = [
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "sunshine_duration",      # in SECONDS (converted to hours in silver)
    "wind_speed_10m_max",
]
HOURLY_VARIABLES = [
    "weather_code",           # hourly sky -> silver takes the most frequent one of the day
]                             # (the DAILY weather_code is the worst hour of the day)
DEFAULT_PAST_DAYS = 1         # yesterday (observed values, more reliable)
MAX_PAST_DAYS = 92            # Open-Meteo limit
FORECAST_DAYS = 7             # today + 6 days (for "city to visit")

# WMO codes documented by Open-Meteo
VALID_WEATHER_CODES = {0, 1, 2, 3, 45, 48, 51, 53, 55, 56, 57, 61, 63, 65, 66, 67,
                       71, 73, 75, 77, 80, 81, 82, 85, 86, 95, 96, 99}


# ---------------------------------------------------------------------------
# Pure Python helpers (no Airflow inside -> easy to test)
# ---------------------------------------------------------------------------
def build_params(cities: list[dict], past_days: int = DEFAULT_PAST_DAYS) -> dict:
    """One request for all cities: latitude=a,b,c&longitude=x,y,z"""
    return {
        "latitude": ",".join(f"{c['lat']:.4f}" for c in cities),
        "longitude": ",".join(f"{c['lon']:.4f}" for c in cities),
        "daily": ",".join(DAILY_VARIABLES),
        "hourly": ",".join(HOURLY_VARIABLES),
        "timezone": "Europe/Paris",
        "past_days": past_days,
        "forecast_days": FORECAST_DAYS,
    }


def check_weather(cities: list[dict], results: list[dict],
                  past_days: int = DEFAULT_PAST_DAYS) -> None:
    """Raise an error (= task fails) if the weather data is not usable."""
    expected_days = past_days + FORECAST_DAYS
    errors = []
    if len(results) != len(cities):
        errors.append(f"expected {len(cities)} locations, got {len(results)}")

    for city, res in zip(cities, results):
        name = city["nom"]
        daily = res.get("daily", {})

        # the API snaps to its grid: the point must stay close to the city
        if abs(res.get("latitude", 999) - city["lat"]) > 0.2 or \
           abs(res.get("longitude", 999) - city["lon"]) > 0.2:
            errors.append(f"{name}: returned point too far from the city")

        if len(daily.get("time", [])) != expected_days:
            errors.append(f"{name}: expected {expected_days} days, got {len(daily.get('time', []))}")
            continue

        for var in DAILY_VARIABLES:
            values = daily.get(var)
            if values is None or len(values) != expected_days:
                errors.append(f"{name}: variable {var} missing or incomplete")
            elif any(v is None for v in values):
                errors.append(f"{name}: null value in {var}")
        if any(e.startswith(name) for e in errors):
            continue

        for i, day in enumerate(daily["time"]):
            tmax, tmin = daily["temperature_2m_max"][i], daily["temperature_2m_min"][i]
            if not (-40 <= tmin <= tmax <= 50):
                errors.append(f"{name} {day}: bad temperatures min={tmin} max={tmax}")
            if daily["precipitation_sum"][i] < 0:
                errors.append(f"{name} {day}: negative precipitation")
            if not (0 <= daily["sunshine_duration"][i] <= 86400):
                errors.append(f"{name} {day}: sunshine out of [0, 86400] s")
            if not (0 <= daily["wind_speed_10m_max"][i] <= 250):
                errors.append(f"{name} {day}: wind out of [0, 250] km/h")
            if daily["weather_code"][i] not in VALID_WEATHER_CODES:
                errors.append(f"{name} {day}: unknown weather_code {daily['weather_code'][i]}")

        hourly = res.get("hourly", {})
        # 24 values per day (+/- 1 on daylight-saving days, local time)
        if abs(len(hourly.get("time", [])) - expected_days * 24) > 2:
            errors.append(f"{name}: expected {expected_days * 24} hours, got {len(hourly.get('time', []))}")
            continue
        for var in HOURLY_VARIABLES:
            values = hourly.get(var) or []
            if len(values) != len(hourly["time"]) or any(v is None for v in values):
                errors.append(f"{name}: hourly {var} missing, incomplete or null")
            elif var == "weather_code" and not set(values) <= VALID_WEATHER_CODES:
                errors.append(f"{name}: unknown hourly weather_code {sorted(set(values) - VALID_WEATHER_CODES)}")

    if errors:
        raise ValueError(f"Quality check failed ({len(errors)} errors):\n- " + "\n- ".join(errors[:20]))


# ---------------------------------------------------------------------------
# DAG
# ---------------------------------------------------------------------------
@task_group(group_id="weather")
def ingest_weather():

    @task
    def create_bronze_table() -> None:
        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        hook.run("""
            CREATE SCHEMA IF NOT EXISTS bronze;
            CREATE TABLE IF NOT EXISTS bronze.weather_raw (
                fetch_date   DATE        NOT NULL,   -- day the API was called
                insee_code   TEXT        NOT NULL,
                payload      JSONB       NOT NULL,   -- raw API answer for this city
                fetched_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (fetch_date, insee_code)
            );
        """)

    @task
    def read_cities() -> list[dict]:
        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        rows = hook.get_records("""
            SELECT insee_code,
                   payload->>'nom',
                   (payload->'centre'->'coordinates'->>1)::float AS lat,   -- [lon, lat] !
                   (payload->'centre'->'coordinates'->>0)::float AS lon
            FROM bronze.cities_raw
            WHERE ingestion_date = (SELECT MAX(ingestion_date) FROM bronze.cities_raw)
            ORDER BY population_rank
        """)
        if not rows:
            raise ValueError("No cities in bronze.cities_raw: run the cities group first")
        print(f"{len(rows)} cities read from bronze.cities_raw")
        return [{"insee_code": r[0], "nom": r[1], "lat": r[2], "lon": r[3]} for r in rows]

    @task
    def get_past_days() -> int:
        """1 by default; a manual run can ask for more history: config {"past_days": 31}."""
        conf = get_current_context()["dag_run"].conf or {}
        past_days = int(conf.get("past_days", Variable.get("weather_past_days", default=DEFAULT_PAST_DAYS)))
        if not 0 <= past_days <= MAX_PAST_DAYS:
            raise ValueError(f"past_days must be between 0 and {MAX_PAST_DAYS}, got {past_days}")
        print(f"past_days = {past_days}")
        return past_days

    @task
    def fetch_weather(cities: list[dict], past_days: int) -> list[dict]:
        response = requests.get(OPEN_METEO_URL, params=build_params(cities, past_days), timeout=120)
        response.raise_for_status()
        results = response.json()
        if isinstance(results, dict):          # only 1 city -> API returns an object
            results = [results]
        print(f"Received weather for {len(results)} locations")
        return results

    @task
    def quality_check(cities: list[dict], results: list[dict], past_days: int) -> list[dict]:
        check_weather(cities, results, past_days)
        print(f"Quality check passed: {len(results)} cities x {past_days + FORECAST_DAYS} days")
        # results come back in the same order as the cities we sent
        return [{"insee_code": c["insee_code"], "payload": r} for c, r in zip(cities, results)]

    @task
    def load_bronze(rows: list[dict]) -> None:
        ctx = get_current_context()
        run_date = (ctx.get("logical_date") or ctx["dag_run"].run_after).date()

        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        conn = hook.get_conn()
        with conn, conn.cursor() as cur:            # one transaction
            cur.execute("DELETE FROM bronze.weather_raw WHERE fetch_date = %s", (run_date,))
            cur.executemany(
                "INSERT INTO bronze.weather_raw (fetch_date, insee_code, payload) VALUES (%s, %s, %s)",
                [(run_date, r["insee_code"], json.dumps(r["payload"])) for r in rows],
            )
        print(f"Loaded {len(rows)} rows into bronze.weather_raw for {run_date}")

    created = create_bronze_table()
    cities = read_cities()
    created >> cities
    past_days = get_past_days()
    results = fetch_weather(cities, past_days)
    load_bronze(quality_check(cities, results, past_days))
