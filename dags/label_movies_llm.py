"""
DAG: label_movies_llm   (manual, no schedule)
--------------------------------------------
Second labeling pass for movies the movie pipeline labeled 'unknown'.

The first labeler (movie pipeline) was NOT allowed to use the title or prior knowledge
of the movie, and answered 'unknown' when genres + overview were not enough
(e.g. Interstellar). This pass gives the LLM the TITLE and the YEAR too.

* Only movies that are 'unknown' AND not adult (silver.stg_movies.is_removed_adult = false).
* Plus a VALIDATION sample of movies already labeled by the movie pipeline, to measure
  how often this pass agrees with the original labels (silver.llm_label_agreement).
* Results go to bronze.movie_mood_llm. The original labels are never modified.
* Resumable and idempotent: movies already labeled by this prompt version are skipped,
  each batch is committed as soon as it is answered.

Config (all optional), e.g. {"max_movies": 200, "validation_size": 300}
Credentials: LLM_API_KEY, LLM_BASE_URL, LLM_MODEL environment variables (.env).
"""
from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import requests
from airflow.sdk import dag, get_current_context, task
from airflow.providers.postgres.hooks.postgres import PostgresHook

WAREHOUSE_CONN_ID = "warehouse"
PROMPT_VERSION = "title-v1"
BATCH_SIZE = 20               # movies per LLM call
PARALLEL_CALLS = 4
MOODS = {"joyful", "calm", "tense", "melancholic", "unknown"}

SYSTEM_PROMPT = """You label movies for MoodFlix, a mood-based movie picker.
For each movie you receive: id, title, year, genres, overview.
You MAY use the title, the year and your own knowledge of the movie.

Choose the dominant emotion a viewer feels during most of the movie:
- joyful: lighthearted, funny, happy, uplifting, or exhilarating adventure
- calm: peaceful, soothing, gentle, contemplative, slow and warm
- tense: sustained suspense, fear, pressure, danger, thrill
- melancholic: sad, wistful, grief, loss, regret, longing
- unknown: you really cannot tell (unknown film AND no useful overview)

Answer ONLY with JSON: {"labels": [{"id": <id>, "mood": "<one of the 5 words>"}, ...]}
with exactly one entry per movie, same ids, lowercase moods."""


# ---------------------------------------------------------------------------
# Pure Python helpers (no Airflow inside -> easy to test)
# ---------------------------------------------------------------------------
def build_messages(movies: list[dict]) -> list[dict]:
    payload = [{"id": m["tmdb_id"], "title": m["title"], "year": m.get("year"),
                "genres": m.get("genres") or [], "overview": (m.get("overview") or "")[:600]}
               for m in movies]
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]


def parse_labels(content: str, expected_ids: list[int]) -> dict[int, str]:
    """Read the LLM answer; keep only valid moods for ids we asked about."""
    text = content.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    data = json.loads(text)
    labels = {}
    for item in data.get("labels", []):
        try:
            movie_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        mood = str(item.get("mood", "")).strip().lower()
        if movie_id in expected_ids and mood in MOODS:
            labels[movie_id] = mood
    return labels


def call_llm(movies: list[dict]) -> dict[int, str]:
    base_url = os.environ["LLM_BASE_URL"].rstrip("/")
    response = requests.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": "Bearer " + os.environ["LLM_API_KEY"],
                 "Content-Type": "application/json"},
        json={"model": os.environ["LLM_MODEL"], "messages": build_messages(movies),
              "temperature": 0, "response_format": {"type": "json_object"}},
        timeout=180,
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    return parse_labels(content, [m["tmdb_id"] for m in movies])


def batches(items: list, size: int) -> list[list]:
    return [items[i:i + size] for i in range(0, len(items), size)]


# ---------------------------------------------------------------------------
# DAG
# ---------------------------------------------------------------------------
@dag(
    dag_id="label_movies_llm",
    schedule=None,                         # manual: run once (resumable)
    start_date=datetime(2026, 11, 28),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=2)},
    tags=["moodflix", "bronze", "movies", "llm"],
    doc_md=__doc__,
)
def label_movies_llm():

    @task
    def check_config() -> None:
        missing = [v for v in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL") if not os.environ.get(v)]
        if missing:
            raise ValueError(f"Missing environment variables: {missing} (add them to .env)")
        print(f"LLM: {os.environ['LLM_MODEL']} at {os.environ['LLM_BASE_URL']}")

    @task
    def create_bronze_table() -> None:
        PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID).run("""
            CREATE SCHEMA IF NOT EXISTS bronze;
            CREATE TABLE IF NOT EXISTS bronze.movie_mood_llm (
                tmdb_id         BIGINT      NOT NULL,
                prompt_version  TEXT        NOT NULL,
                llm_model       TEXT        NOT NULL,
                mood            TEXT        NOT NULL,
                is_validation   BOOLEAN     NOT NULL,   -- true = movie already labeled (agreement check)
                labeled_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (tmdb_id, prompt_version)
            );
        """)

    @task
    def select_movies() -> list[dict]:
        conf = get_current_context()["dag_run"].conf or {}
        max_movies = conf.get("max_movies")              # None = all
        validation_size = int(conf.get("validation_size", 300))
        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        base_cols = """m.tmdb_id, m.title, extract(year from m.release_date)::int,
                       m.genres_json, m.overview"""
        todo = hook.get_records(f"""
            SELECT {base_cols}, false
            FROM silver.stg_movies m
            WHERE m.labeled_mood = 'UNKNOWN' AND NOT m.is_removed_adult
              AND NOT EXISTS (SELECT 1 FROM bronze.movie_mood_llm l
                              WHERE l.tmdb_id = m.tmdb_id AND l.prompt_version = %s)
            ORDER BY m.vote_count DESC NULLS LAST, m.tmdb_id
            {"LIMIT " + str(int(max_movies)) if max_movies else ""}
        """, parameters=(PROMPT_VERSION,))
        already_validated = hook.get_first(
            "SELECT count(*) FROM bronze.movie_mood_llm WHERE is_validation AND prompt_version = %s",
            parameters=(PROMPT_VERSION,))[0]
        validation = hook.get_records(f"""
            SELECT {base_cols}, true
            FROM silver.stg_movies m
            WHERE m.labeled_mood <> 'UNKNOWN' AND NOT m.is_removed_adult AND m.has_genre
              AND NOT EXISTS (SELECT 1 FROM bronze.movie_mood_llm l
                              WHERE l.tmdb_id = m.tmdb_id AND l.prompt_version = %s)
            ORDER BY md5(m.tmdb_id::text)                 -- stable random sample
            LIMIT %s
        """, parameters=(PROMPT_VERSION, max(validation_size - already_validated, 0)))
        rows = [{"tmdb_id": int(r[0]), "title": r[1], "year": r[2],
                 "genres": r[3] if isinstance(r[3], list) else json.loads(r[3] or "[]"),
                 "overview": r[4], "is_validation": r[5]} for r in todo + validation]
        print(f"{len(todo)} unknown movies + {len(validation)} validation movies to label")
        return rows

    @task(execution_timeout=timedelta(hours=2))
    def label(movies: list[dict]) -> dict:
        if not movies:
            print("Nothing to label")
            return {"labeled": 0, "failed_batches": 0}
        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        model = os.environ["LLM_MODEL"]
        by_id = {m["tmdb_id"]: m for m in movies}
        labeled, failed = 0, 0

        def work(batch):
            try:
                return batch, call_llm(batch), None
            except Exception as exc:                     # one bad batch must not stop the run
                return batch, {}, exc

        with ThreadPoolExecutor(max_workers=PARALLEL_CALLS) as pool:
            for batch, labels, error in pool.map(work, batches(movies, BATCH_SIZE)):
                if error:
                    failed += 1
                    print(f"batch failed ({len(batch)} movies): {error}")
                    continue
                conn = hook.get_conn()
                with conn, conn.cursor() as cur:        # commit each batch (resumable)
                    cur.executemany(
                        """INSERT INTO bronze.movie_mood_llm
                               (tmdb_id, prompt_version, llm_model, mood, is_validation)
                           VALUES (%s, %s, %s, %s, %s)
                           ON CONFLICT (tmdb_id, prompt_version) DO UPDATE
                           SET mood = EXCLUDED.mood, llm_model = EXCLUDED.llm_model,
                               labeled_at = now()""",
                        [(i, PROMPT_VERSION, model, mood, by_id[i]["is_validation"])
                         for i, mood in labels.items()])
                labeled += len(labels)
                print(f"saved {labeled}/{len(movies)} labels")
        total = len(batches(movies, BATCH_SIZE))
        if failed > total * 0.2:
            raise ValueError(f"{failed}/{total} batches failed: check the API key / model / quota")
        return {"labeled": labeled, "failed_batches": failed}

    @task
    def quality_check(result: dict) -> None:
        hook = PostgresHook(postgres_conn_id=WAREHOUSE_CONN_ID)
        rows = hook.get_records("""
            SELECT mood, count(*) FROM bronze.movie_mood_llm
            WHERE prompt_version = %s GROUP BY 1 ORDER BY 2 DESC""", parameters=(PROMPT_VERSION,))
        print(f"run result: {result}; labels by mood: {rows}")
        bad = [m for m, _ in rows if m not in MOODS]
        if bad:
            raise ValueError(f"Invalid moods stored: {bad}")

    ok = check_config()
    created = create_bronze_table()
    movies = select_movies()
    ok >> created >> movies
    quality_check(label(movies))


label_movies_llm()
