"""MoodFlix demo web app (http://localhost:8090).

Read-only: it queries the gold / silver tables built by dbt and never writes to them.
Location: the browser asks for the user's position (geolocation) and we take the
nearest of our cities; the user can also pick the city in a list.
The 4 options are the same as in the warehouse (silver.sim_requests):
  MATCH_CITY        target = mood of the user's city today (real weather)
  OPPOSITE_CITY     target = opposite of the city mood
  KEEP_USER_MOOD    target = mood the user describes (classified by the LLM)
  CHANGE_USER_MOOD  target = opposite of the mood the user describes
Movies: recommendable movies (adult titles removed) of the target mood, the 300 best of
that mood by Bayesian TMDB rating, shuffled a little (same rule as fact_recommendation).
City to visit: another city whose mood today is the target mood (else a JOYFUL city).
Events: upcoming events of both cities, with their sarcastic punchline.
"""
import os
from contextlib import closing
from pathlib import Path
from typing import Literal

import psycopg2
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

app = FastAPI(title="MoodFlix demo")
MOODS = {"JOYFUL", "CALM", "TENSE", "MELANCHOLIC", "UNKNOWN"}
MOVIES_PER_REQUEST = 5


class Choice(BaseModel):
    city: str = Field(min_length=5, max_length=5)          # INSEE code
    mode: Literal["MATCH_CITY", "OPPOSITE_CITY", "KEEP_USER_MOOD", "CHANGE_USER_MOOD"]
    feeling: str = Field(default="", max_length=500)


MOOD_PROMPT = """You read a short message (any language) where a person says how they feel.
Return the person's CURRENT dominant mood as exactly one label:
- JOYFUL: happy, excited, celebrating, full of energy
- CALM: relaxed, peaceful, quietly content
- TENSE: stressed, worried, angry, nervous, under pressure
- MELANCHOLIC: sad, lonely, nostalgic, tired and low
- UNKNOWN: unrelated text or not enough evidence
Judge from reactions and situations too, not only from emotion words.
Examples:
"I got the job!!! calling everyone" -> JOYFUL
"Sunday, tea, a blanket, nothing to do" -> CALM
"Exam tomorrow, I keep checking my notes and can't sleep" -> TENSE
"Found old photos of my grandmother, sat on the floor for an hour" -> MELANCHOLIC
"I went to the supermarket" -> UNKNOWN
Return only the label."""


def classify_mood(text: str) -> str:
    if not text.strip():
        raise HTTPException(422, "Tell us how you feel first.")
    if not os.environ.get("LLM_API_KEY"):
        raise HTTPException(503, "No LLM configured (LLM_API_KEY in .env).")
    try:
        response = requests.post(
            os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions",
            headers={"Authorization": "Bearer " + os.environ["LLM_API_KEY"]},
            json={"model": os.environ["LLM_MODEL"], "temperature": 0,
                  "messages": [{"role": "system", "content": MOOD_PROMPT},
                               {"role": "user", "content": text}]},
            timeout=60)
        response.raise_for_status()
        code = response.json()["choices"][0]["message"]["content"].strip().upper().strip(".")
        if code not in MOODS:
            raise ValueError(code)
        return code
    except (requests.RequestException, ValueError, KeyError, IndexError, AttributeError):
        raise HTTPException(502, "Mood detection is temporarily unavailable. Please try again.")


def connect():
    return closing(psycopg2.connect(""))     # PGHOST, PGUSER... come from the environment


@app.get("/")
def index():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/cities")
def cities():
    with connect() as db, db.cursor() as cur:
        cur.execute("""select insee_code, city_name, department_code from gold.dim_city
                       where is_current_top_n order by city_name""")
        return cur.fetchall()


@app.get("/nearest")
def nearest(lat: float, lon: float):
    """Nearest of our cities to the user's position (great-circle distance)."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(422, "Invalid position.")
    with connect() as db, db.cursor() as cur:
        cur.execute("""
            select insee_code, city_name,
                   round((2 * 6371 * asin(sqrt(
                       power(sin(radians(latitude - %(lat)s) / 2), 2)
                       + cos(radians(%(lat)s)) * cos(radians(latitude))
                         * power(sin(radians(longitude - %(lon)s) / 2), 2))))::numeric, 1) as km
            from gold.dim_city
            where is_current_top_n
            order by km limit 1""", {"lat": lat, "lon": lon})
        code, name, km = cur.fetchone()
        return {"insee_code": code, "city_name": name, "distance_km": float(km)}


WEATHER_COLUMNS = ("date", "weather_group", "temp_max_c", "temp_min_c", "precipitation_mm",
                   "sunshine_hours", "wind_max_kmh", "city_mood")
WEATHER_SQL = """
    select weather_date, weather_group, temp_max_c, temp_min_c, precipitation_mm,
           sunshine_hours, wind_max_kmh, city_mood_code
    from silver.city_mood_daily
    where insee_code = %s and weather_date between %s and %s
    order by weather_date"""


def weather_rows(cur, code, first_day, last_day):
    cur.execute(WEATHER_SQL, (code, first_day, last_day))
    return [dict(zip(WEATHER_COLUMNS, [str(row[0])] + [
        float(v) if v is not None and not isinstance(v, str) else v for v in row[1:]]))
        for row in cur.fetchall()]


@app.get("/weather")
def weather(city: str):
    """Today's weather and mood of the city (the page uses it as its background theme,
    and the user decides to go WITH the city mood or AGAINST it)."""
    with connect() as db, db.cursor() as cur:
        cur.execute("select max(weather_date) from silver.city_mood_daily "
                    "where insee_code = %s and weather_date <= current_date", (city,))
        day = cur.fetchone()[0]
        days = weather_rows(cur, city, day, day) if day else []
        if not days:
            raise HTTPException(404, "No weather data for this city yet.")
        return days[0]


@app.post("/recommend")
def recommend(choice: Choice):
    user_mood = "UNKNOWN"
    if choice.mode in ("KEEP_USER_MOOD", "CHANGE_USER_MOOD"):
        user_mood = classify_mood(choice.feeling)
        if user_mood == "UNKNOWN":
            raise HTTPException(422, "We could not read a mood in that. Tell us a bit more?")

    with connect() as db, db.cursor() as cur:
        # 1. the user's city and its mood today (latest weather day not in the future)
        cur.execute("""
            select w.insee_code, w.city_name, w.weather_date, w.city_mood_code, w.weather_group
            from silver.city_mood_daily w
            where w.insee_code = %s and w.weather_date <= current_date
            order by w.weather_date desc limit 1""", (choice.city,))
        context = cur.fetchone()
        if not context:
            raise HTTPException(404, "No weather data for this city yet.")
        home_code, home_name, day, city_mood, weather_group = context

        # 2. target mood
        base = city_mood if choice.mode in ("MATCH_CITY", "OPPOSITE_CITY") else user_mood
        target = base
        if choice.mode in ("OPPOSITE_CITY", "CHANGE_USER_MOOD"):
            cur.execute("select opposite_mood_code from gold.dim_mood where mood_code = %s", (base,))
            target = cur.fetchone()[0]

        # 3. movies: same ranking rule as gold.fact_recommendation (live random here)
        cur.execute("""
            with quality as (
                select movie_key, title, release_year, genres, mood_source,
                       (coalesce(vote_count, 0) / (coalesce(vote_count, 0) + 500.0)) * coalesce(tmdb_rating, 6.0)
                       + (500.0 / (coalesce(vote_count, 0) + 500.0)) * 6.0 as q
                from gold.dim_movie
                where is_recommendable and movie_mood_code = %s
                order by q desc limit 300
            )
            select title, release_year, replace(genres, '|', ', '), mood_source
            from quality order by q + 1.5 * random() desc limit %s""",
            (target, MOVIES_PER_REQUEST))
        movies = [dict(title=t, year=y, genres=g, source=s) for t, y, g, s in cur.fetchall()]

        # 4. a city to visit: target mood today, else a JOYFUL city
        cur.execute("""
            select c.insee_code, c.city_name, c.region_name, w.city_mood_code
            from silver.city_mood_daily w
            join gold.dim_city c on c.insee_code = w.insee_code and c.is_current_top_n
            where w.weather_date = %s and w.insee_code <> %s
              and w.city_mood_code in (%s, 'JOYFUL')
            order by (w.city_mood_code = %s) desc, random() limit 1""",
            (day, home_code, target, target))
        city = cur.fetchone()
        city_weather = weather_rows(cur, city[0], day, day) if city else []

        # 5. upcoming events of both cities (punchline included)
        events = []
        for role, code, name in (("current", home_code, home_name),
                                 ("destination", city[0] if city else None, city[1] if city else None)):
            if code is None:
                continue
            cur.execute("""
                select emoji, title, date_label, venue_name, event_url, punchline
                from gold.city_events_upcoming
                where insee_code = %s and ends_at_local >= now() at time zone 'Europe/Paris'
                order by display_rank limit 3""", (code,))
            events.append({"role": role, "city": name, "items": cur.fetchall()})

    return {
        "day": day.isoformat(), "home_city": home_name, "city_mood": city_mood,
        "weather_group": weather_group, "user_mood": user_mood, "target": target,
        "movies": movies,
        "city": None if not city else dict(name=city[1], region=city[2], mood=city[3],
                                           weather=city_weather[0] if city_weather else None),
        "events": events,
    }
