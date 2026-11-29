# Weather & cities pipeline

Daily pipeline that computes the **mood of the 300 largest cities of metropolitan France**
from their weather. It provides the "City is feeling" part of MoodFlix and the
`dim_city`, `dim_mood` and `dim_date` dimensions of the star schema.

```
API Géo (cities) ──► Airflow moodflix_daily, group cities  ──► bronze.cities_raw
Open-Meteo       ──► Airflow moodflix_daily, group weather ──► bronze.weather_raw
                                                           │
                              dbt build (last task of moodflix_daily)
                                                           ▼
                     silver.stg_cities, silver.stg_weather_daily, silver.city_mood_daily
                     gold.dim_city, gold.dim_mood, gold.dim_date
```

## Sources

| Source | Content | Access | Update |
|---|---|---|---|
| [API Géo](https://geo.api.gouv.fr/decoupage-administratif/communes) | All French communes: INSEE code, name, department, region, population, centre coordinates | REST, JSON, no key | Daily (the list changes very rarely) |
| [Open-Meteo](https://open-meteo.com/en/docs) | Daily weather: WMO code, min/max temperature, precipitation, sunshine, max wind | REST, JSON, no key (free non-commercial tier: 10,000 calls/day) | Daily |

All 300 cities are requested in **one** Open-Meteo call (comma-separated coordinates),
far below the free-tier limit.

## How to run (Windows / PowerShell)

Requirements: Docker Desktop.

The whole project runs from the single `compose.yml` (see the main README).

1. Copy `.env.example` to `.env` and set the passwords.
2. From the repository root: `docker compose up -d --build`
3. Open Airflow at http://localhost:8080 (no login in local mode).
4. Activate and trigger `moodflix_daily` (first time: config `{"past_days": 31}`).
5. The warehouse is reachable on `localhost:5433` (database/user from `.env`).

Useful commands:
```
docker compose exec airflow dbt build --project-dir /opt/airflow/dbt
docker compose exec warehouse psql -P pager=off -U moodflix -d moodflix
```

## Airflow task groups (DAG `moodflix_daily`, every day at 06:00 UTC)

The cities and weather steps are two task groups of the daily DAG (files
`dags/ingest_cities.py` and `dags/ingest_weather.py`). The DAG ends with ONE
`refresh_warehouse` task (`dbt build`) that runs only if every group succeeded.

### group `cities`
`create_bronze_table` → `extract_top_cities` → `quality_check` → `load_bronze`

* Downloads all communes, keeps metropolitan France (department code on 2 characters:
  `01`–`95`, `2A`, `2B`), excludes municipal arrondissements, keeps the **N most
  populated** (`TOP_N_CITIES`, Airflow Variable, default 300).
* Quality checks: exactly N cities, no duplicate INSEE code, INSEE code = 5-character
  text, coordinates inside metropolitan France, population > 0.

### group `weather` — after `cities`
`create_bronze_table` → `read_cities` → `get_past_days` → `fetch_weather` → `quality_check` → `load_bronze`

* Requests yesterday + today + 6 days of forecast (8 days) for every city: daily values
  + the hourly weather code (to know the sky of most of the day).
* Quality checks: one answer per city, 8 days per city, no null value,
  −40 °C ≤ min ≤ max ≤ 50 °C, precipitation ≥ 0, sunshine in [0, 86 400] s,
  wind in [0, 250] km/h, known WMO code, returned grid point close to the city.
* 2 retries (2 min apart) if the API is down.
* Then `refresh_warehouse` runs `dbt build`: all models and all dbt tests.

The DAG uses `max_active_runs=1` and every group is **idempotent**: a run deletes and re-inserts
the rows of its own date in one transaction, so re-running a day never duplicates data.

## dbt models

| Layer | Model | Grain | Notes |
|---|---|---|---|
| silver | `stg_cities` | 1 row per city (latest load) | Flattens the JSON. GeoJSON order is `[longitude, latitude]`. |
| silver | `stg_weather_daily` | 1 row per city per day | **Incremental**. Explodes the 8 days of each answer, keeps the **most recent fetch** for each day, sunshine seconds → hours, WMO code → `weather_group`. |
| silver | `city_mood_daily` | 1 row per city per day | Applies the mood rules below. |
| silver | `moods` (seed) | 5 rows | Mood vocabulary, `seeds/moods.csv`. |
| gold | `dim_mood` | 1 row per mood | Role-playing dimension (city / user / target mood). |
| gold | `dim_city` | 1 row per city | **Incremental with stable `city_key`**: existing cities keep their key, new cities get the next key, cities leaving the top N stay with `is_current_top_n = false`. Key 0 = not applicable. |
| gold | `dim_date` | 1 row per day 2026–2027 | Key `YYYYMMDD`, key 0 = unknown. |

Tests and documentation: `models/*/schema.yml` (33 tests: unique / not null keys,
accepted values of `weather_group` and moods, relationships city → city and
mood → `dim_mood`).

### Mood rules (first matching rule wins)

| # | Mood | Condition |
|---|---|---|
| 1 | `TENSE` | storm (WMO 95–99) **or** wind ≥ 50 km/h **or** max temperature ≥ 35 °C |
| 2 | `MELANCHOLIC` | precipitation ≥ 2 mm **or** sunshine < 1 h |
| 3 | `JOYFUL` | sunshine ≥ 5 h **and** precipitation < 1 mm |
| 4 | `CALM` | everything else |

No temperature condition for `JOYFUL`: in winter there are only ~9 h of daylight,
a "warm" condition would make every city sad from November to March.

Movie labels from the movie pipeline are lowercase (`joyful`, …); compare with
`upper(...)` when joining to `dim_mood.mood_code`.

## Results (28/11/2026)

* `bronze.cities_raw`: 300 cities. #1 Paris (2,103,778 inhabitants), #300 La Teste-de-Buch (27,566).
* Two runs on the same day → still 300 rows (idempotency checked).
* `bronze.weather_raw`: 300 rows per fetch day; `silver.city_mood_daily`: 2,400 rows (300 cities × 8 days).
* `dbt build`: 33 / 33 PASS. Weather steps: ~16 s.
* Mood on 28/11/2026, 10 largest cities: 9 `JOYFUL` (dry, 5.9–9 h of sunshine), Nantes `CALM` (1.7 mm, 2.8 h).

## Data-quality findings

* **Overseas communes** (Nouméa, Dumbéa, Faaa, Punaauia: department codes 987/988)
  passed the first filter (`97x` only). The quality check stopped the pipeline before
  loading; the filter now keeps 2-character department codes only.
* **WMO daily code describes the worst hour of the day**: e.g. Paris 27/11 code 3
  (overcast) with 7.1 h of sunshine, 02/12 code 61 (rain) with 0 mm. The mood therefore
  combines code, precipitation, sunshine and wind instead of the code alone, and since
  29/11 the pipeline also loads the **hourly** codes: `weather_group` (shown in the app)
  is now the most frequent sky of the daytime hours 08:00–19:59, while the daily
  "worst hour" code is kept as `worst_weather_group` to detect storms.
* **The same day is forecast several times** (one per daily fetch): silver keeps the
  latest fetch.
* **Concurrent runs** both executed `CREATE SCHEMA IF NOT EXISTS` and one failed
  (`pg_namespace_nspname_index`): fixed with `max_active_runs=1`.
* Coordinates order (`[lon, lat]` in GeoJSON vs `latitude, longitude` in Open-Meteo)
  is a classic trap: checked by the bounding box test.

## Integration notes

* This stack uses its own warehouse database `moodflix` (port 5433). To merge with the
  movie pipeline into the shared `lyonflix` database, point `WAREHOUSE_*` to it:
  bronze tables have different names (`cities_raw`, `weather_raw` vs `movies`), no clash.
* `dim_city` has no `climate_type` / `is_coastal` (no source); it has department,
  region, population and `is_current_top_n` instead.
