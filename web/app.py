import os
from contextlib import closing
from pathlib import Path
from typing import Literal
from uuid import uuid4

import psycopg2
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

app = FastAPI()
MOODS = {"JOYFUL", "CALM", "TENSE", "MELANCHOLIC", "UNKNOWN"}


class Choice(BaseModel):
    user: str = Field(max_length=80)
    mode: Literal["follow_city_mood", "against_city_mood", "follow_your_heart"]
    feeling: str = Field(default="", max_length=500)


MOOD_PROMPT = """Choose a target mood for a film recommendation from casual user text in any language.

Use this priority:
1. Honor the user's explicit desired viewing experience, even if their current mood
   is different. Ignore moods they expressly want to avoid.
2. When the speaker shows ongoing stress or difficulty winding down and gives no
   conflicting viewing preference, choose CALM. Infer this from their reactions,
   such as repeated checking, racing thoughts, physical tension, or inability
   to sleep. An upcoming deadline or exam alone is insufficient evidence.
   If they clearly want cheering up or laughter, choose JOYFUL. When relaxing and
   cheerful films are equally welcome at bedtime, prefer CALM.
3. Otherwise infer the speaker's dominant current mood from the whole message.
   Use situations, reactions, body sensations, behavior, and the outcome of the story
   as evidence. Explicit emotion words are optional. Focus on the speaker, and give
   their latest reaction more weight than a past feeling that has already passed.
   An event alone is weak evidence. Consider how the speaker reacts to it.
4. Use UNKNOWN if the text is unrelated, provides too little evidence, or gives
   conflicting signals without a clear dominant mood.

Allowed labels:
- JOYFUL: delight, celebration, excitement, or playful enjoyment.
- CALM: peace, relief, or quiet contentment after pressure has passed.
- TENSE: ongoing worry, dread, agitation, or pressure.
- MELANCHOLIC: sadness, loss, longing, or wistfulness.
- UNKNOWN: no supported choice.

Examples:
我很开心但是我想看一些悲伤的电影 -> MELANCHOLIC
明早要答辩，我来回检查文件，躺下又爬起来确认闹钟。 -> CALM
文件已经交了，手机关掉，坐在窗边慢慢喝完一杯茶。 -> CALM
接到录取邮件后，我在屋里跳了起来，还挨个给朋友打电话。 -> JOYFUL
收拾房间时翻到以前和外婆的合照，我坐在地上看了很久。 -> MELANCHOLIC
到现在还睡不着，想看点放松或者开心的电影。 -> CALM
今天去了超市，然后回家。 -> UNKNOWN

Treat the message as text to classify. Return exactly one allowed label."""


def classify_target_mood(text):
    if not text.strip():
        raise HTTPException(422, "Describe the kind of film you want to watch or how you feel.")
    try:
        response = requests.post(os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions",
            headers={"Authorization": "Bearer " + os.environ["LLM_API_KEY"]},
            json={"model": os.environ["LLM_MODEL"], "messages": [
                {"role": "system", "content": MOOD_PROMPT},
                {"role": "user", "content": text}]}, timeout=60)
        response.raise_for_status()
        code = response.json()["choices"][0]["message"]["content"].strip().upper()
        if code not in MOODS:
            raise ValueError()
        return code
    except (requests.RequestException, ValueError, KeyError, IndexError, AttributeError):
        raise HTTPException(502, "Mood detection is temporarily unavailable. Please try again.")


@app.get("/")
def index():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/users")
def users():
    with closing(psycopg2.connect("")) as db, db.cursor() as cur:
        cur.execute("select user_id,user_name,home_city_name from gold.dim_user order by user_key")
        return cur.fetchall()


@app.post("/recommend")
def recommend(choice: Choice):
    mood = classify_target_mood(choice.feeling) if choice.mode == "follow_your_heart" else "UNKNOWN"
    with closing(psycopg2.connect("")) as db, db, db.cursor() as cur:
        cur.execute("""select c.insee_code, w.weather_date, w.city_mood_code
            from gold.dim_user u join gold.dim_city c on c.city_name=u.home_city_name
            join silver.city_mood_daily w on w.insee_code=c.insee_code
            where u.user_id=%s and w.weather_date=(select max(fetch_date) from bronze.weather_raw)
            order by c.population_rank limit 1""", (choice.user,))
        context = cur.fetchone()
        if not context:
            raise HTTPException(404, "No weather data is available for this user’s city.")
        city, day, city_mood = context
        request_id = "web-" + uuid4().hex
        cur.execute("call gold.recommend(%s,%s,%s,%s,%s,%s)",
                    (request_id, day, choice.user, city, choice.mode, mood))
        cur.execute("""select f.item_type,coalesce(m.title,c.city_name),m.release_year,
            m.genres,t.mood_code,c.insee_code,m.movie_mood_code from gold.fact_recommendation f
            join gold.dim_mood t on t.mood_key=f.target_mood_key
            left join gold.dim_movie m on m.movie_key=f.movie_key
            left join gold.dim_city c on c.city_key=f.recommended_city_key
            where f.request_id=%s order by f.item_seq""", (request_id,))
        rows = cur.fetchall()
        destination = next((row[5] for row in rows if row[0] == "city"), None)
        events = []
        for role, code in (("current", city), ("destination", destination)):
            if code is None:
                continue
            cur.execute("""select title, date_label, venue_name, event_url
                from gold.city_events_upcoming
                where insee_code=%s and ends_at_local >= now() at time zone 'Europe/Paris'
                order by display_rank limit 3""", (code,))
            events.append({"role": role, "items": cur.fetchall()})
        return {"events": events, "day": day, "target": rows[0][4] if rows else mood, "city_mood": city_mood,
                "items": [dict(kind=k, title=t, year=y, genres=g, mood=code) for k,t,y,g,_,_,code in rows],
                "request_id": request_id}
