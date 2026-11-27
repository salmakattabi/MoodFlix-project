"""Label the newest 12,000 MongoDB movies released in 2016–2026."""
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

from pymongo import MongoClient

MOODS = {"joyful", "melancholic", "calm", "tense", "unknown"}
PROMPT = """Label movies for LyonFlix's mood-based movie picker. You receive two fields, genres and overview.
Choose the dominant emotion viewers are likely to feel for most of the movie. Use only these fields.
Do not draw on the title, familiarity with a franchise, or prior knowledge of the movie.

Label meanings
- joyful: Lighthearted, amusing, happy, or exhilarating in the spirit of a heroic adventure.
  For action, adventure, or science fiction, favor joyful when the story centers on a superhero growing
  into the role, using powers to overcome a crisis, or stepping up to stop a villain.
  Favor joyful when recruiting a team and bringing heroes together to face an enemy drives the story.
  A global crisis can motivate the recruitment. Favor tense when a hero is forced to fight and the
  focus is captivity, escape, or an ongoing threat. Action, Adventure, and Science Fiction genre tags
  alone do not establish that a movie is about superheroes.
- melancholic: Wistful or sorrowful, with loss, separation, regret, or longing as a sustained emotional
  focus. A death that mainly sets an investigation or chase in motion is insufficient on its own.
- calm: Peaceful or soothing, with a focus on everyday companionship, quiet observation, or slowly
  forming connections. Favor calm when a character chooses solitude and explores their identity,
  seeks direction, or forms connections through unhurried daily activities.
  Choose calm for a reflective journey centered on revisiting the past, exploring one's identity,
  or finding direction in life when the overview develops this through observations along the way,
  scenery, or changing seasons. The characters may travel alone or together. Choose unknown when
  only the route, places, or itinerary are given and the tone is unclear.
  Favor melancholic when solitude follows loss or separation and longing, regret, or difficulty
  letting go runs through the story. Consider why the character is alone and how they live afterward.
  Living alone, leaving home, natural scenery, or the Drama genre alone cannot establish the tone.
  An overview that mentions no danger is insufficient on its own to justify calm.
- tense: Sustained worry, fear, or a sense of pressure. Pursuit, survival, an approaching threat,
  or unresolved danger dominates the viewing experience. A villain, combat, or superpowers alone
  are insufficient to justify tense.
- unknown: The genres and overview offer too little evidence of mood, or the clearest experience
  is something such as spectacle or curiosity that does not reasonably fit the four other labels.

Decision rules
Identify what the overview emphasizes: what the protagonist wants, what they face, and what experience
runs through the story. Use genres to interpret how the events are presented. Danger in a comedy
can be funny, heroes assembling to fight can be exhilarating, and fighting for survival under duress
can sustain tension. When Comedy is the only genre, or Animation, Family, and Comedy all appear,
favor joyful as a comic adventure. Chases, hauntings, and escapes can all be comic situations.
In these cases, favor tense only when the overview clearly emphasizes sustained fear or pressure.

When genres suggest different moods, favor the mood supported by concrete cues in the overview.
An absurd misunderstanding can support joyful, for example, and a sustained chase can support tense.
If two moods have support and neither clearly dominates the viewing experience, choose unknown.

If the overview gives only a concert venue, set list, competition arrangements, or subject matter
without cues to tone, choose unknown. When a work on the same subject explicitly conveys celebration,
parody, mourning, or contemplation, choose the label supported by those cues.

Return exactly one lowercase English word: joyful, melancholic, calm, tense, or unknown."""


def classify(genres, overview):
    if not genres and not overview:
        return "unknown"
    payload = {
        "model": os.environ["LLM_MODEL"],
        "messages": [
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": json.dumps({"genres": genres, "overview": overview})},
        ],
    }
    request = Request(
        os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + os.environ["LLM_API_KEY"]},
    )
    with urlopen(request, timeout=90) as response:
        mood = json.load(response)["choices"][0]["message"]["content"].strip().lower()
    if mood not in MOODS:
        raise ValueError("Model returned an invalid mood label")
    return mood


BATCH_SIZE = 12_000
RELEASE_WINDOW = {"release_date": {"$gte": "2016-01-01", "$lt": "2027-01-01"}}


def label_history(movies):
    fields = {"genres": 1, "overview": 1, "mood": 1}
    order = [("release_date", -1), ("tmdb_id", 1)]
    selected = list(movies.find(RELEASE_WINDOW, fields).sort(order).limit(BATCH_SIZE))
    if len(selected) < BATCH_SIZE:
        raise SystemExit(f"Found {len(selected)} eligible movies; import the full historical CSV first.")

    missing = {"mood": {"$nin": sorted(MOODS)}}
    labeled = 0
    for movie in selected:
        if movie.get("mood") in MOODS:
            continue
        mood = classify(movie.get("genres") or [], (movie.get("overview") or "").strip())
        result = movies.update_one({"_id": movie["_id"], **missing}, {"$set": {"mood": mood}})
        labeled += result.modified_count
        if labeled and labeled % 100 == 0:
            print(f"Saved {labeled} new labels", flush=True)

    ids = [movie["_id"] for movie in selected]
    verified = movies.count_documents({"_id": {"$in": ids}, "mood": {"$in": sorted(MOODS)}})
    if verified != BATCH_SIZE:
        raise RuntimeError(f"Verified {verified}/{BATCH_SIZE} labels; rerun to resume.")
    print(f"Verified {verified} labels in MongoDB ({labeled} newly saved).")


def main():
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).with_name(".env"))
    with MongoClient(os.getenv("MONGO_HOST", "localhost"), int(os.getenv("MONGO_PORT", "27019")),
                     username=os.environ["MONGO_USER"], password=os.environ["MONGO_PASSWORD"],
                     authSource="admin", serverSelectionTimeoutMS=4000) as client:
        label_history(client.lyonflix.movies)



if __name__ == "__main__":
    main()
