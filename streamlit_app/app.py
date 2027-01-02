"""MoodFlix app (Streamlit) - http://localhost:8501

Read-only: it queries the gold / silver tables built by dbt and never writes to them.
Location: the browser gives the user's position and we take the nearest of our cities;
the user can also pick the city in the list.
The user makes TWO choices:
  1. City mood: MATCH (same mood as my city today) or FIGHT (the opposite)
     -> decides the CITY TO VISIT: another city whose mood today is that mood
        (else a JOYFUL city), with its events.
  2. My mood (typed, classified by the LLM): KEEP it or CHANGE it (the opposite)
     -> decides the MOVIES: recommendable movies (adult titles removed) of that mood,
        the 300 best by Bayesian TMDB rating, shuffled a little
        (same rule as fact_recommendation).
Events: upcoming events of both cities, with their sarcastic punchline.
"""
import base64
import html
import os
from pathlib import Path
import random

import psycopg2
import requests
import streamlit as st
from streamlit_js_eval import get_geolocation

LOGO = Path(__file__).with_name("logo.png")          # MoodFlix mascot (cloud with popcorn)
st.set_page_config(page_title="MoodFlix", page_icon=str(LOGO) if LOGO.exists() else "🍿",
                   layout="centered")

MOVIES_PER_REQUEST = 5
MOOD_LABELS = {"JOYFUL": "Joyful", "CALM": "Calm", "TENSE": "Tense",
               "MELANCHOLIC": "Melancholic", "UNKNOWN": "Unknown"}
SKY_ICONS = {"clear": "☀️", "cloudy": "☁️", "fog": "🌫️", "drizzle": "🌦️",
             "rain": "🌧️", "snow": "❄️", "storm": "⛈️"}
CITY_CHOICES = {
    "MATCH": ("Match my city", "Visit a city with the same mood as yours today"),
    "FIGHT": ("Fight my city", "Visit a city with the opposite mood"),
}
MOOD_CHOICES = {
    "KEEP": ("Keep my mood", "Movies that match how you feel"),
    "CHANGE": ("Change my mood", "Movies that flip how you feel"),
}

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


# ---------------------------------------------------------------- database access
def query(sql, params=None):
    """Run a read-only query on the warehouse (PGHOST, PGUSER... come from the environment)."""
    with psycopg2.connect("") as db, db.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


@st.cache_data(ttl=3600)
def load_cities():
    return query("""select insee_code, city_name, department_code from gold.dim_city
                    where is_current_top_n order by city_name""")


def nearest_city(lat, lon):
    """Nearest of our cities to the user's position (great-circle distance in km)."""
    rows = query("""
        select insee_code, city_name,
               round((2 * 6371 * asin(sqrt(
                   power(sin(radians(latitude - %(lat)s) / 2), 2)
                   + cos(radians(%(lat)s)) * cos(radians(latitude))
                     * power(sin(radians(longitude - %(lon)s) / 2), 2))))::numeric, 1)
        from gold.dim_city
        where is_current_top_n
        order by 3 limit 1""", {"lat": lat, "lon": lon})
    return rows[0] if rows else None


@st.cache_data(ttl=600)
def today_weather(code):
    """Weather and mood of the city on the latest day that is not in the future."""
    rows = query("""
        select weather_date, weather_group, temp_min_c, temp_max_c, precipitation_mm,
               sunshine_hours, wind_max_kmh, city_mood_code
        from silver.city_mood_daily
        where insee_code = %s and weather_date <= current_date
        order by weather_date desc limit 1""", (code,))
    if not rows:
        return None
    keys = ("day", "sky", "tmin", "tmax", "rain", "sun", "wind", "mood")
    return dict(zip(keys, rows[0]))


def opposite(mood):
    rows = query("select opposite_mood_code from gold.dim_mood where mood_code = %s", (mood,))
    return rows[0][0] if rows else mood


def recommend_movies(target):
    return query("""
        with quality as (
            select title, release_year, genres,
                   (coalesce(vote_count, 0) / (coalesce(vote_count, 0) + 500.0)) * coalesce(tmdb_rating, 6.0)
                   + (500.0 / (coalesce(vote_count, 0) + 500.0)) * 6.0 as q
            from gold.dim_movie
            where is_recommendable and movie_mood_code = %s
            order by q desc limit 300
        )
        select title, release_year, replace(genres, '|', ', ')
        from quality order by q + 1.5 * random() desc limit %s""",
        (target, MOVIES_PER_REQUEST))


def recommend_city(day, home_code, target):
    rows = query("""
        select c.insee_code, c.city_name, c.region_name, w.city_mood_code
        from silver.city_mood_daily w
        join gold.dim_city c on c.insee_code = w.insee_code and c.is_current_top_n
        where w.weather_date = %s and w.insee_code <> %s
          and w.city_mood_code in (%s, 'JOYFUL')
        order by (w.city_mood_code = %s) desc, random() limit 1""",
        (day, home_code, target, target))
    return rows[0] if rows else None


def upcoming_events(code):
    return query("""
        select emoji, title, date_label, venue_name, event_url, punchline
        from gold.city_events_upcoming
        where insee_code = %s and ends_at_local >= now() at time zone 'Europe/Paris'
        order by display_rank limit 3""", (code,))


# ---------------------------------------------------------------- LLM (user's mood)
def classify_mood(text):
    """Returns (mood, error message)."""
    if not os.environ.get("LLM_API_KEY"):
        return None, "No LLM configured (LLM_API_KEY in .env)."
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
    except (requests.RequestException, ValueError, KeyError, IndexError):
        return None, "Mood detection is temporarily unavailable. Please try again."
    if code not in MOOD_LABELS:
        return None, "Mood detection is temporarily unavailable. Please try again."
    if code == "UNKNOWN":
        return None, "We could not read a mood in that. Tell us a bit more?"
    return code, None


# ---------------------------------------------------------------- weather background
SKY_BACKGROUND = {
    "clear": "linear-gradient(#ffdf8a, #fff4d6 45%, #f6f3eb)",
    "cloudy": "linear-gradient(#c9d2dc, #e6e9ec 50%, #f1f0ec)",
    "fog": "linear-gradient(#cfd0cc, #e4e4e0 60%, #ecebe7)",
    "drizzle": "linear-gradient(#a9b3bd, #d6dade 55%, #e6e7e7)",
    "rain": "linear-gradient(#8a96a3, #c3c9cf 55%, #dcdedf)",
    "storm": "linear-gradient(#5b6472, #9ba3ad 55%, #c9cdd1)",
    "snow": "linear-gradient(#dfe8f1, #f2f6f9 55%, #f7f8f9)",
}
SKY_CSS = """
#sky{position:fixed;inset:0;z-index:-1;overflow:hidden;pointer-events:none}
[data-testid="stMain"],[data-testid="stHeader"]{position:relative;z-index:1;background:transparent}
.sun{position:absolute;top:-90px;right:-90px;width:340px;height:340px;border-radius:50%;
  background:radial-gradient(circle,#ffd23f 0 34%,rgba(255,200,60,.55) 35%,rgba(255,200,60,0) 70%);
  animation:pulse 6s ease-in-out infinite}
.rays{position:absolute;top:-260px;right:-260px;width:680px;height:680px;border-radius:50%;
  background:repeating-conic-gradient(rgba(255,205,70,.28) 0 6deg,rgba(255,205,70,0) 6deg 18deg);
  -webkit-mask:radial-gradient(circle,#000 30%,transparent 70%);mask:radial-gradient(circle,#000 30%,transparent 70%);
  animation:spin 80s linear infinite}
.cloud{position:absolute;width:260px;height:80px;border-radius:80px;opacity:.9;animation:drift linear infinite}
.cloud:before,.cloud:after{content:"";position:absolute;background:inherit;border-radius:50%}
.cloud:before{width:120px;height:120px;top:-60px;left:40px}
.cloud:after{width:150px;height:150px;top:-80px;right:30px}
.drop{position:absolute;top:-12vh;width:2px;border-radius:2px;
  background:linear-gradient(rgba(70,90,115,0),rgba(70,90,115,.75));animation:fall linear infinite}
.flake{position:absolute;top:-5vh;border-radius:50%;background:#fff;
  box-shadow:0 0 4px rgba(120,140,160,.6);animation:snow linear infinite}
.fogband{position:absolute;left:-30%;width:160%;height:140px;filter:blur(18px);
  background:linear-gradient(90deg,transparent,rgba(255,255,255,.65),transparent);
  animation:fog 26s ease-in-out infinite alternate}
.flash{position:absolute;inset:0;background:#fff;opacity:0;animation:flash 7s infinite}
@keyframes pulse{50%{transform:scale(1.06)}}
@keyframes spin{to{transform:rotate(360deg)}}
@keyframes drift{from{transform:translateX(-320px)}to{transform:translateX(calc(100vw + 320px))}}
@keyframes fall{to{transform:translate(-40px,115vh)}}
@keyframes snow{50%{transform:translate(30px,55vh)}to{transform:translate(-10px,110vh)}}
@keyframes fog{to{transform:translateX(18%)}}
@keyframes flash{0%,91%,95%,100%{opacity:0}92%,94%{opacity:.55}93%{opacity:.1}}
@media (prefers-reduced-motion:reduce){#sky *{animation:none!important}.drop,.flake{display:none}}
"""


def sky_html(sky):
    """HTML of the animated background for one sky (positions drawn at random)."""
    rnd = random.Random(sky)                       # same picture for the same sky
    parts = []

    def clouds(n, color, top):
        for _ in range(n):
            parts.append(
                f'<div class="cloud" style="top:{rnd.uniform(*top):.0f}px;background:{color};'
                f'scale:{rnd.uniform(.7, 1.4):.2f};animation-duration:{rnd.uniform(55, 110):.0f}s;'
                f'animation-delay:-{rnd.uniform(0, 110):.0f}s"></div>')

    def drops(n, length, speed):
        for _ in range(n):
            parts.append(
                f'<div class="drop" style="left:{rnd.uniform(-5, 105):.1f}vw;'
                f'height:{rnd.uniform(*length):.0f}px;animation-duration:{rnd.uniform(*speed):.2f}s;'
                f'animation-delay:-{rnd.uniform(0, 2):.2f}s"></div>')

    if sky == "clear":
        parts += ['<div class="rays"></div>', '<div class="sun"></div>']
        clouds(2, "#fff", (60, 220))
    elif sky == "cloudy":
        parts.append('<div class="sun" style="opacity:.35"></div>')
        clouds(7, "#f4f6f8", (-20, 260))
    elif sky == "fog":
        for i in range(5):
            parts.append(f'<div class="fogband" style="top:{i * 20 + 5}vh;'
                         f'animation-delay:-{rnd.uniform(0, 26):.0f}s"></div>')
    elif sky == "drizzle":
        clouds(6, "#c7ced6", (-40, 120))
        drops(45, (8, 14), (1.4, 2.2))
    elif sky == "rain":
        clouds(8, "#9aa4af", (-50, 110))
        drops(130, (14, 26), (0.6, 1.1))
    elif sky == "storm":
        clouds(9, "#6f7884", (-60, 100))
        drops(170, (18, 30), (0.45, 0.8))
        parts.append('<div class="flash"></div>')
    elif sky == "snow":
        clouds(5, "#eef2f6", (-40, 120))
        for _ in range(90):
            d = rnd.uniform(3, 8)
            parts.append(f'<div class="flake" style="left:{rnd.uniform(-5, 105):.1f}vw;width:{d:.0f}px;'
                         f'height:{d:.0f}px;animation-duration:{rnd.uniform(7, 14):.1f}s;'
                         f'animation-delay:-{rnd.uniform(0, 14):.1f}s"></div>')
    background = SKY_BACKGROUND.get(sky, "#f6f3eb")
    return (f"<style>{SKY_CSS}.stApp{{background:{background}}}</style>"
            f'<div id="sky" aria-hidden="true">{"".join(parts)}</div>')


PAGE_CSS = """<style>
.stApp{background:#f6f3eb}
.stElementContainer:has(iframe[title*="streamlit_js_eval"]){position:absolute;width:0;height:0;overflow:hidden}
.brandrow{display:flex;align-items:center;gap:14px}
.brandrow img{width:86px;height:auto;filter:drop-shadow(0 4px 8px rgba(0,0,0,.15))}
h1.brand{font-family:Georgia,serif;letter-spacing:-1.5px;font-size:2.6rem;margin:0}
.today{display:inline-block;padding:12px 18px;border-radius:14px;margin:6px 0 14px;
  background:rgba(255,253,247,.85);border:1px solid rgba(0,0,0,.12)}
.today .big{font-size:1.6rem;font-weight:600;margin-right:10px}
.card{background:rgba(255,253,247,.9);border:1px solid #d9d4c6;border-radius:12px;padding:12px 16px;margin-bottom:8px}
.card small{color:#646154}
.punch{font-style:italic;color:#46551c}
</style>"""


def esc(value):
    return html.escape(str(value)) if value is not None else ""


def weather_line(w):
    return (f"{w['tmin']:.0f}–{w['tmax']:.0f} °C · {w['rain']} mm · "
            f"{w['sun']} h sun · wind {w['wind']:.0f} km/h")


# ---------------------------------------------------------------- page
st.markdown(PAGE_CSS, unsafe_allow_html=True)
logo_tag = ""
if LOGO.exists():
    logo_tag = f'<img src="data:image/png;base64,{base64.b64encode(LOGO.read_bytes()).decode()}" alt="">'
st.markdown(f'<div class="brandrow">{logo_tag}<h1 class="brand">MoodFlix</h1></div>', unsafe_allow_html=True)
st.title("What should you watch tonight?")

try:
    cities = load_cities()
except psycopg2.Error:
    st.error("Could not load the cities. Is the warehouse built (dbt build)?")
    st.stop()
if not cities:
    st.error("No cities in the warehouse yet. Run the Airflow DAG moodflix_daily first.")
    st.stop()

codes = [c[0] for c in cities]
names = {c[0]: f"{c[1]} ({c[2]})" for c in cities}
city_names = {c[0]: c[1] for c in cities}

# 1. where is the user? (browser location, or the list)
if "city" not in st.session_state:
    st.session_state.city = None
    st.session_state.locate = True                 # ask the browser once at start
    st.session_state.loc_message = "Where are you? Allow location or pick your city."

link_city = st.query_params.get("city")           # e.g. ?city=69123 (shareable link)
if link_city in codes and st.session_state.get("link_city") != link_city:
    st.session_state.link_city = link_city
    st.session_state.city = link_city
    st.session_state.locate = False
    st.session_state.loc_message = f"You are in {city_names[link_city]}."

if st.session_state.locate:
    position = get_geolocation()                   # None until the browser answers
    if position is not None:
        st.session_state.locate = False
        coords = position.get("coords") if isinstance(position, dict) else None
        if coords:
            found = nearest_city(coords["latitude"], coords["longitude"])
            if found:
                st.session_state.city = found[0]
                st.session_state.loc_message = (
                    f"You are near {found[1]} ({found[2]} km). Not right? Pick your city.")
        else:
            st.session_state.loc_message = "Location refused: pick your city in the list."

left, right = st.columns([3, 1], vertical_alignment="bottom")
with left:
    chosen = st.selectbox("Your city", codes,
                          index=codes.index(st.session_state.city) if st.session_state.city in codes else None,
                          format_func=names.get, placeholder="Choose your city…")
with right:
    if st.button("📍 Locate me", use_container_width=True):
        st.session_state.locate = True
        st.session_state.loc_message = "Finding where you are…"
        st.rerun()

if chosen != st.session_state.city:
    st.session_state.city = chosen
    st.session_state.loc_message = f"You are in {city_names[chosen]}." if chosen else ""
st.caption(st.session_state.loc_message)

if not st.session_state.city:
    st.stop()
home = st.session_state.city
weather = today_weather(home)
if weather is None:
    st.warning("No weather data for this city yet.")
    st.stop()

# 2. today's weather: animated background + one line
st.markdown(sky_html(weather["sky"]), unsafe_allow_html=True)
st.markdown(
    f'<div class="today"><span class="big">{SKY_ICONS.get(weather["sky"], "❔")} '
    f'{weather["tmax"]:.0f}°</span><b>{esc(city_names[home])} today · {esc(weather["sky"])}</b> · '
    f'{esc(weather_line(weather))} · <b>City mood: {MOOD_LABELS[weather["mood"]]}</b></div>',
    unsafe_allow_html=True)

# 3. the two choices
col_city, col_mood = st.columns(2)
with col_city:
    city_choice = st.radio("Your city's mood → city to visit", list(CITY_CHOICES),
                           format_func=lambda c: CITY_CHOICES[c][0],
                           captions=[c[1] for c in CITY_CHOICES.values()])
with col_mood:
    mood_choice = st.radio("Your mood → movies", list(MOOD_CHOICES),
                           format_func=lambda c: MOOD_CHOICES[c][0],
                           captions=[c[1] for c in MOOD_CHOICES.values()])
feeling = st.text_area("How do you feel right now?", max_chars=500,
                       placeholder="For example: exam tomorrow, I keep checking my notes and can't sleep.",
                       help="Your message is sent to the configured AI service to detect a mood.")

if not st.button("Get recommendations", type="primary"):
    st.stop()

# 4. the two target moods
if not feeling.strip():
    st.warning("Tell us how you feel first.")
    st.stop()
with st.spinner("Reading your mood…"):
    user_mood, problem = classify_mood(feeling)
if problem:
    st.warning(problem)
    st.stop()
movie_target = user_mood if mood_choice == "KEEP" else opposite(user_mood)
city_target = weather["mood"] if city_choice == "MATCH" else opposite(weather["mood"])

st.caption(f"{city_names[home]} on {weather['day']}: {weather['sky']} → city mood "
           f"{MOOD_LABELS[weather['mood']]} · your mood {MOOD_LABELS[user_mood]}")

# 5. movies (from the user's mood)
st.subheader(f"Movies · {MOOD_LABELS[movie_target]}")
movies = recommend_movies(movie_target)
if not movies:
    st.info("No matching movies were found.")
for title, year, genres in movies:
    st.markdown(f'<div class="card">🎬 <b>{esc(title)}</b><br>'
                f'<small>{esc(" · ".join(str(x) for x in (year, genres) if x))}</small></div>',
                unsafe_allow_html=True)

# 6. a city to visit (from the city's mood)
st.subheader(f"City to visit · {MOOD_LABELS[city_target]}")
city = recommend_city(weather["day"], home, city_target)
if city:
    city_weather = today_weather(city[0])
    extra = f" · {SKY_ICONS.get(city_weather['sky'], '')} {weather_line(city_weather)}" if city_weather else ""
    st.markdown(f'<div class="card">🧳 <b>{esc(city[1])}</b><br>'
                f'<small>{esc(city[2])} · mood today {MOOD_LABELS[city[3]]}{esc(extra)}</small></div>',
                unsafe_allow_html=True)

# 7. events of both cities, with their punchline
for heading, code in ((f"Get off the couch in {city_names[home]}", home),
                      (f"Or go out in {city[1]}" if city else None, city[0] if city else None)):
    if code is None:
        continue
    st.subheader(heading)
    events = upcoming_events(code)
    if not events:
        st.write("No upcoming events. Fine, watch the movie.")
    for emoji, title, date_label, venue, url, punchline in events:
        link = f' · <a href="{esc(url)}" target="_blank">View event</a>' if url and url.startswith(("http://", "https://")) else ""
        st.markdown(f'<div class="card">{esc(emoji)} <b>{esc(title)}</b><br>'
                    f'<small>{esc(" · ".join(x for x in (date_label, venue) if x))}</small>{link}'
                    f'<br><span class="punch">{esc(punchline)}</span></div>',
                    unsafe_allow_html=True)
