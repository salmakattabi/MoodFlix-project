# Events pipeline

Daily pipeline that finds the **upcoming events** (concerts, matches, festivals, shows…)
in the same 300 French cities as the weather pipeline, and attaches a **sarcastic
punchline** that pushes the user to close MoodFlix and go out.

Events are shown for the **user's city** and for the **city we suggest to visit**.

```
OpenAgenda (OpenDataSoft export) ──► Airflow moodflix_daily, group events ──► bronze.events_raw
                                                                          │ dbt build
                                                                          ▼
                       silver.stg_events  ──►  gold.city_events_upcoming
                       seeds: event_categories, event_punchlines
```

## Source

| Source | Content | Access |
|---|---|---|
| [OpenAgenda public events](https://public.opendatasoft.com/explore/dataset/evenements-publics-openagenda/) on OpenDataSoft | Title, description, keywords, dates, venue, address, coordinates, **INSEE code**, status, attendance mode, image, link | REST export, JSON, no key, open licence |

On 28/11/2026: 19,694 upcoming events in France, 120 in Lyon, 807 in Paris.

## Task group `events` (DAG `moodflix_daily`, every day at 06:00 UTC, after `cities`)

`create_bronze_table` → `read_cities` → `fetch_events` → `quality_check` → `load_bronze`, then the DAG's final `dbt build`

* **One export call**: every event in France still running today or starting within the
  next `events_horizon_days` days (Airflow Variable, default 14).
* **Matching to our cities**: by `location_insee` (same code as `dim_city`); when the
  INSEE code is missing (~3 % in Paris), by the normalized city name
  (`Saint-Étienne` → `saint etienne`).
* **Quality checks** (task fails if broken): export not empty, no duplicate uid,
  ≤ 10 % of events with missing uid / title / dates / coordinates / unreadable status,
  first date ≤ last date, at least one event kept.
* **Out of scope is not an error**: events of other cities or overseas are simply skipped.
  An event more than **25 km** from its city centre is dropped (wrong name match such as
  Saint-Denis de La Réunion vs Saint-Denis 93, or swapped coordinates).
* Idempotent (delete + insert of the run date in one transaction), `max_active_runs=1`,
  2 retries if the API is down.

## dbt models

| Layer | Model | Content |
|---|---|---|
| silver | `stg_events` | Latest fetch, parsed fields, local time (Europe/Paris), `is_free`, **category**. Keeps status 1 (scheduled) and 2 (re-scheduled), on-site or mixed events only. |
| seed | `event_categories` | 9 categories with label, emoji, mood (`dim_mood` codes) and `is_recommended`. |
| seed | `event_punchlines` | 3 sarcastic sentences (English) per recommended category, `{city}` = city name. |
| gold | `city_events_upcoming` | Recommended events not finished yet, with `city_key`, category, emoji, mood, punchline, `days_until_start`, `is_this_week`, `display_rank`. |

### Category rules (first match wins, in title + keywords + short description)

The app is in English; the **keywords stay in French** because the events are
written in French. Category codes, labels, punchlines and date labels are in English.

| Category | Label | Examples of (French) keywords | Mood | In the app? |
|---|---|---|---|---|
| work | Jobs & training | recrutement, emploi, intérim, formation, forum, séminaire, entreprise, French Tech | — | **no** |
| sport | Sport | match, foot, rugby, basket, marathon, trail, tournoi, yoga | JOYFUL | yes |
| music | Music | concert, jazz, rock, blues, rap, électro, techno, DJ, chorale | JOYFUL | yes |
| show | Shows | théâtre, spectacle, humour, stand-up, farce, cabaret, cirque, danse | JOYFUL | yes |
| games | Games & meetups | jeux, échecs, quiz, karaoké, apéro, repas, troc, bricolage, conversation | JOYFUL | yes |
| party | Party | fête, festival, carnaval, soirée, bal, lumière(s), illuminations, Noël | JOYFUL | yes |
| market | Markets & good deals | marché, brocante, vide-grenier, salon, dégustation, vins, artisanal | JOYFUL | yes |
| culture | Culture | exposition, musée, vernissage, visite, photographie, art, collection, conférence | CALM | yes |
| other | Other | no keyword found | CALM | yes |

**How the rules were tuned on real data.** First run: `autre` (now `other`) was the largest category
(1,650 of 4,911 events, 34 %). A sample of 40 of them showed that about half were
**professional events** (job forums, temp agencies, training, seminars), which do not fit
"go out and have fun": they now get the category `work` and are excluded from the app.
The others were real outings with missing keywords (techno nights, Ionesco's play,
photo exhibitions, markets, wine fair, plant swap) and keywords were added.
`rencontre` was removed from `games` (too broad: "rencontre avec un auteur",
"rencontre professionnelle").

**Result on 28/11/2026** (4,984 upcoming events in our cities): culture 1,077,
**work 1,074 (22 %, excluded)**, music 749, other 745 (15 %, down from 34 %), sport 466,
show 364, party 251, games 194, market 64 → **3,910 events recommended**.

### Display order

`display_rank` (per city): **one-off events first** (lasting ≤ 1 day), by start time,
then long-running events already open (exhibitions running for months), so the app
shows first what really happens this week.

`date_label` is built in English from the start/end times (one-off: `Sat 28 Nov, 19:00`,
long-running: `15 Oct – 16 Jan 2027`); the original French label is kept in `date_label_fr`.
Event titles and descriptions come from OpenAgenda and stay in French.

The punchline is chosen **deterministically** from the event uid
(`hashtext(uid) % number of sentences of the category`): the same event always gets the same sentence, so re-running the
pipeline gives identical results.

## Data-quality findings

* `category` is always empty and `keywords_fr` is free text written by each organizer
  (e.g. "blues bastringue déguingandé"): we classify events ourselves.
* `status`, `attendancemode`, `timings` are **JSON stored as text**, and the same status
  appears with 5 different texts (the list of translations varies). We read the numeric
  `id`: 1 scheduled (20,451), 2 re-scheduled (18), 4 postponed (1), 5 full (105),
  6 cancelled (7) — only 1 and 2 are kept.
* Dates are in UTC (18:00 UTC = 19:00 in Paris): converted to Europe/Paris in silver.
* The export also contains overseas events (country code FR): out of scope, not errors.

## Example (real Lyon events, 28/11/2026)

| # | Event | Category | Date | Punchline |
|---|---|---|---|---|
| 1 | PALOOKA (Tom Waits tribute) | music | Sat 28 Nov, 19:00 | "Your algorithm thinks you only like 12 songs. Prove it wrong. 🎶" |
| 3 | Rencontre d'échecs à The Monkey Pub (free) | games | Sun 29 Nov, 17:00 | "More social than a group chat where everyone leaves you on read. ♟️" |
| 5 | Apéro des randonneurs | sport | Tue 1 Dec, 19:00 | one of the 3 sport punchlines |

Cancelled, full, online, professional and finished events are removed. `dbt build`: 53 / 53 PASS.

Seeds use `+full_refresh: true` (tiny reference tables always rebuilt from the CSV,
so adding a column to a CSV never breaks the build).
