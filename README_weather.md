
# Weather and Cities Pipeline

This pipeline collects weather data for the 300 most populated cities in metropolitan France and assigns a mood to each city based on its weather conditions.

It is part of MoodFlix and powers the **"City is feeling"** feature. The data is also used to build the `dim_city`, `dim_mood` and `dim_date` dimensions in our star schema.

## Pipeline Overview

```text
API Géo (cities) ──► Airflow moodflix_daily, cities group  ──► bronze.cities_raw
Open-Meteo       ──► Airflow moodflix_daily, weather group ──► bronze.weather_raw
                                                               │
                                      dbt build (last task)
                                                               ▼
                     silver.stg_cities, silver.stg_weather_daily, silver.city_mood_daily
                     gold.dim_city, gold.dim_mood, gold.dim_date
```

## Data Sources

| Source | Data | Access | Update |
|---|---|---|---|
| [API Géo](https://geo.api.gouv.fr/decoupage-administratif/communes) | French communes: INSEE code, name, department, region, population and coordinates | REST API, JSON, no API key | Daily |
| [Open-Meteo](https://open-meteo.com/en/docs) | Daily weather: WMO code, min/max temperature, precipitation, sunshine and maximum wind speed | REST API, JSON, no API key (free non-commercial plan: 10,000 calls/day) | Daily |

Weather data for all 300 cities is retrieved in a single Open-Meteo request using comma-separated coordinates. This keeps the number of API calls well below the free-tier limit.

## Running the Pipeline

**Requirements:** Docker Desktop.

The project runs through the main `compose.yml` file.

On Windows, using PowerShell:

1. Copy `.env.example` and rename it to `.env`.
2. Add the required passwords and configuration values.
3. Open a terminal at the project root and run:

```bash
docker compose up -d --build
```

4. Open Airflow at http://localhost:8080 (no login required in local mode).
5. Enable the `moodflix_daily` DAG and trigger it. For the first run, use:

```json
{"past_days": 31}
```

6. The warehouse is available at `localhost:5433`. The database name and username are defined in `.env`.

Useful commands:

```bash
docker compose exec airflow dbt build --project-dir /opt/airflow/dbt
docker compose exec warehouse psql -P pager=off -U moodflix -d moodflix
```

## Airflow Workflow

The `moodflix_daily` DAG runs every day at 06:00 UTC. It contains two task groups: `cities` and `weather`.

At the end of the DAG, the `refresh_warehouse` task runs `dbt build`, but only after both groups have completed successfully.

### Cities Group

Tasks:

`create_bronze_table` → `extract_top_cities` → `quality_check` → `load_bronze`

This group downloads the list of French communes and keeps only those located in metropolitan France. Municipal arrondissements are excluded, and the N most populated cities are selected.

The number of cities is controlled by the `TOP_N_CITIES` Airflow Variable, which is set to 300 by default.

The department filter keeps two-character codes: `01`–`95`, `2A` and `2B`.

Before loading the data, the pipeline checks that:

- Exactly N cities have been selected.
- INSEE codes are unique and contain five characters.
- Coordinates are within metropolitan France.
- Population values are greater than zero.

### Weather Group

This group starts after the cities group has finished.

Tasks:

`create_bronze_table` → `read_cities` → `get_past_days` → `fetch_weather` → `quality_check` → `load_bronze`

For each city, the pipeline retrieves eight days of weather data: yesterday, today and the next six days.

The request includes daily weather information and hourly weather codes, which help identify the most common sky conditions during the day.

Before saving the results, the pipeline checks that:

- Each city has one response.
- Each city has exactly eight days of weather data.
- There are no null values.
- Temperatures are between -40 °C and 50 °C, with minimum temperature not exceeding maximum temperature.
- Precipitation is non-negative.
- Sunshine duration is between 0 and 86,400 seconds.
- Wind speed is between 0 and 250 km/h.
- WMO codes are valid.
- The returned coordinates are close to the requested city.

If the API is unavailable, the pipeline retries twice, with a two-minute delay between attempts.

Once both groups finish successfully, `refresh_warehouse` runs `dbt build` to update the models and run the dbt tests.

### Re-running the Pipeline

The DAG uses `max_active_runs=1` to prevent multiple runs from processing the warehouse at the same time.

Both groups are idempotent. Before inserting data for a given date, the pipeline deletes the existing rows for that date and inserts the new ones in a single transaction.

This means that running the same date more than once does not create duplicate records.

## dbt Models

The data is processed through the silver and gold layers before being used by the application.

| Layer | Model | Grain | Description |
|---|---|---|---|
| silver | `stg_cities` | One row per city (latest load) | Flattens the source JSON. GeoJSON coordinates are stored as `[longitude, latitude]`. |
| silver | `stg_weather_daily` | One row per city per day | Incremental model. Expands the eight-day responses, keeps the latest fetch for each day, converts sunshine from seconds to hours and maps WMO codes to `weather_group`. |
| silver | `city_mood_daily` | One row per city per day | Applies the mood classification rules. |
| silver | `moods` (seed) | 5 rows | Contains the mood labels from `seeds/moods.csv`. |
| gold | `dim_mood` | One row per mood | Shared mood dimension for city, user and target mood. |
| gold | `dim_city` | One row per city | Incremental model with stable `city_key` values. Existing cities keep their keys, new cities get the next available key, and cities outside the top N remain with `is_current_top_n = false`. Key 0 represents not applicable. |
| gold | `dim_date` | One row per day (2026–2027) | Uses `YYYYMMDD` as the key. Key 0 represents an unknown date. |

The models are documented in `models/*/schema.yml`. There are 104 tests covering unique and non-null keys, accepted values for weather groups and moods, and relationships between cities and moods.

## Mood Classification

Each city receives a mood based on its weather conditions. The rules are checked in the following order, and the first matching condition determines the result.

| Priority | Mood | Condition |
|---|---|---|
| 1 | `TENSE` | Storm (WMO 95–99), wind ≥ 50 km/h or maximum temperature ≥ 35 °C |
| 2 | `MELANCHOLIC` | Precipitation ≥ 2 mm or sunshine below 1 hour |
| 3 | `JOYFUL` | Sunshine ≥ 5 hours and precipitation below 1 mm |
| 4 | `CALM` | All other cases |

There is no temperature condition for `JOYFUL`. During winter, daylight lasts only around nine hours, so adding a temperature requirement would classify too many cities as sad from November to March.

Movie moods are stored in lowercase (`joyful`, `melancholic`, etc.). When joining them with `dim_mood.mood_code`, we use `upper(...)` to match the uppercase city mood values.

## Results (28/11/2026)

The following results were obtained during testing:

- `bronze.cities_raw` contains 300 cities. Paris is ranked first with 2,103,778 inhabitants, while La Teste-de-Buch is ranked 300th with 27,566 inhabitants.
- Running the pipeline twice on the same day still gives 300 city records, confirming that no duplicates are created.
- `bronze.weather_raw` contains 300 rows per fetch day.
- `silver.city_mood_daily` contains 2,400 rows (300 cities × 8 days).
- All 33 dbt tests passed.
- The weather tasks take approximately 16 seconds to complete.

For the ten most populated cities on 28/11/2026, nine were classified as `JOYFUL`, with dry weather and between 5.9 and 9 hours of sunshine. Nantes was classified as `CALM`, with 1.7 mm of precipitation and 2.8 hours of sunshine.

## Issues Encountered

During development, we found a few issues and made changes to solve them.

### 1. Overseas Communes

Some overseas cities, including Nouméa, Dumbéa, Faaa and Punaauia, were initially included because their department codes started with `97`.

The quality check caught this before the data was loaded. We then changed the filter to keep only two-character department codes.

### 2. Daily WMO Codes

We noticed that the daily WMO code represents the worst weather condition recorded during the day.

For example, Paris had code 3 (overcast) on 27/11 despite receiving 7.1 hours of sunshine. On 02/12, it had code 61 (rain) despite having 0 mm of precipitation.

Using the daily code alone would not give an accurate picture of the weather. We therefore combine it with precipitation, sunshine and wind speed.

Since 29/11, the pipeline also retrieves hourly weather codes. The `weather_group` displayed in the application represents the most frequent sky condition between 08:00 and 19:59. The original daily code is kept separately as `worst_weather_group` to detect storms.

### 3. Repeated Weather Forecasts

Open-Meteo can return data for the same date in several daily requests. To avoid keeping multiple versions, the silver model keeps the most recent fetch for each city and date.

### 4. Concurrent Airflow Runs

Two runs initially tried to execute `CREATE SCHEMA IF NOT EXISTS` at the same time. This caused a PostgreSQL error involving `pg_namespace_nspname_index`.

We fixed this by setting `max_active_runs=1`.

### 5. Coordinates

GeoJSON stores coordinates as `[longitude, latitude]`, while Open-Meteo expects latitude and longitude as separate parameters.

We checked the coordinate order using a geographic bounding-box test.

## Integration with MoodFlix

All project data is stored in the same PostgreSQL warehouse database, `moodflix`, available on port 5433.

Weather, cities, events and movies use separate bronze tables, so they can all be stored in the same database without conflicts.

The `dim_city` dimension contains department, region, population and `is_current_top_n`. It does not include `climate_type` or `is_coastal`, since these fields are not available from our current data sources.
