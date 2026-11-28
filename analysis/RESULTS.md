# Analytical queries and results

Queries: [`queries.sql`](queries.sql). Results computed on **28/11/2026** on the real
warehouse (300 cities, 30 days of weather history, 9,998 movies, 4,984 upcoming events).

The business questions were **rewritten for Project 2**: the scope moved from Lyon only
to the **300 largest cities of metropolitan France**, and events were added. Each question
keeps the spirit of a Project 1 question (in brackets).

Run them:

```
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()   # Windows: keep accents
Get-Content analysis\queries.sql | docker compose exec -T warehouse psql -P pager=off -U moodflix -d moodflix
```

---

## Q1. What is the mood of French cities today, and which regions are the happiest?
*(P1: "What is the overall mood of Lyon at a given time?")*

| Mood | Cities | % |
|---|---|---|
| JOYFUL | 269 | 89.7 |
| CALM | 20 | 6.7 |
| MELANCHOLIC | 11 | 3.7 |

| Region | Cities | % JOYFUL | % MELANCHOLIC |
|---|---|---|---|
| Île-de-France | 120 | 100.0 | 0.0 |
| Nouvelle-Aquitaine | 21 | 100.0 | 0.0 |
| Occitanie | 17 | 100.0 | 0.0 |
| Grand Est | 15 | 100.0 | 0.0 |
| Bourgogne-Franche-Comté | 7 | 100.0 | 0.0 |
| Auvergne-Rhône-Alpes | 31 | 96.8 | 0.0 |
| Provence-Alpes-Côte d'Azur | 30 | 90.0 | 3.3 |
| Centre-Val de Loire | 8 | 87.5 | 0.0 |
| Hauts-de-France | 22 | 86.4 | 4.5 |
| Pays de la Loire | 12 | 33.3 | 8.3 |
| Normandie | 8 | 0.0 | 37.5 |
| Bretagne | 7 | 0.0 | 71.4 |

**Conclusion.** On 28/11/2026, a sunny day over most of France, 9 cities out of 10 are
JOYFUL; only the north-west (Brittany 71 % melancholic, Normandy) stays under clouds and
rain.

## Q2. Which weather factors drive the city mood? (last 30 days)
*(P1: "What are the most influential urban factors for estimating Lyon's mood?")*

| Mood | City-days | Sun (h) | Rain (mm) | Wind (km/h) | Max temp (°C) | Most frequent sky |
|---|---|---|---|---|---|---|
| JOYFUL | 3,738 | 7.8 | 0.1 | 14.5 | 13.1 | cloudy |
| MELANCHOLIC | 2,923 | 2.0 | 8.1 | 19.3 | 12.2 | rain |
| CALM | 2,215 | 3.6 | 0.4 | 15.1 | 11.1 | rain |
| TENSE | 124 | 3.2 | 16.4 | 24.1 | 15.3 | storm |

**Conclusion.** Sunshine and rain separate the moods; wind and storms define TENSE days
(rare in November: 1.4 % of city-days). Temperature barely differs between moods, which
justifies having no temperature condition for JOYFUL in winter. The "most frequent sky"
of JOYFUL days is *cloudy*: the daily WMO code reports the worst hour of the day, which
is why the mood rules combine code, rain, sunshine and wind instead of the code alone.
(The moods are computed from these variables, so this table describes how the rules
behave on real weather rather than an independent finding.)

## Q3. Happiest and gloomiest large cities over the last 30 days (50 largest cities)

| Ranking | City | Region | % JOYFUL days | % MELANCHOLIC days | Sun (h/day) |
|---|---|---|---|---|---|
| happiest | Perpignan | Occitanie | 77 | 3 | 7.1 |
| happiest | Marseille | Provence-Alpes-Côte d'Azur | 67 | 23 | 7.5 |
| happiest | Montpellier | Occitanie | 63 | 30 | 5.8 |
| happiest | Rennes | Bretagne | 60 | 30 | 5.7 |
| happiest | Toulon | Provence-Alpes-Côte d'Azur | 57 | 27 | 6.9 |
| gloomiest | Dijon | Bourgogne-Franche-Comté | 30 | 57 | 4.3 |
| gloomiest | Mulhouse | Grand Est | 30 | 53 | 3.3 |
| gloomiest | Besançon | Bourgogne-Franche-Comté | 37 | 53 | 4.3 |
| gloomiest | Grenoble | Auvergne-Rhône-Alpes | 30 | 53 | 4.6 |
| gloomiest | Metz | Grand Est | 43 | 50 | 4.1 |

**Conclusion.** The Mediterranean arc (Perpignan, Marseille, Montpellier, Toulon) was the
happiest this month; the north-east and centre-east (Dijon, Mulhouse, Besançon, Grenoble,
Metz) the gloomiest. Rennes is a surprise: a dry, sunny November there.

## Q4. Movies matching the current mood of a city, and movies of the opposite mood (Lyon)
*(P1: "Which movies best reflect / do not match Lyon's current mood?")*

Lyon is JOYFUL today, so its opposite is MELANCHOLIC (ranking: Bayesian TMDB rating).

| Relation | Mood | Movie | Year | Rating | Votes | Mood source |
|---|---|---|---|---|---|---|
| matches Lyon | JOYFUL | Swapped | 2026 | 8.9 | 2,255 | labeled |
| matches Lyon | JOYFUL | Michael | 2026 | 8.6 | 4,581 | llm_title |
| matches Lyon | JOYFUL | Spider-Man: Into the Spider-Verse | 2018 | 8.4 | 18,029 | labeled |
| matches Lyon | JOYFUL | Avatar Aang: The Last Airbender | 2026 | 9.1 | 1,343 | labeled |
| matches Lyon | JOYFUL | Avengers: Endgame | 2019 | 8.2 | 29,028 | labeled |
| opposite | MELANCHOLIC | The Help | 2011 | 8.2 | 9,354 | labeled |
| opposite | MELANCHOLIC | Jojo Rabbit | 2019 | 8.0 | 10,776 | llm_title |
| opposite | MELANCHOLIC | Lion | 2016 | 8.0 | 7,104 | labeled |
| opposite | MELANCHOLIC | La La Land | 2016 | 7.9 | 18,614 | labeled |
| opposite | MELANCHOLIC | Me Before You | 2016 | 7.9 | 13,662 | labeled |

**Conclusion.** The Bayesian ranking favours well-known, well-rated films; movies
labeled by the LLM second pass (*Michael*, *Jojo Rabbit*) now appear among the top picks.

## Q5. Where to go this week for a JOYFUL mood, and what to do there? (forecast + events)

| City | Region | JOYFUL days (/7) | Sun (h/day) | Max temp (°C) | Events this week | Joyful events |
|---|---|---|---|---|---|---|
| Draguignan | Provence-Alpes-Côte d'Azur | 7 | 8.2 | 12.8 | 52 | 19 |
| Marseille | Provence-Alpes-Côte d'Azur | 7 | 7.9 | 13.7 | 51 | 18 |
| Nice | Provence-Alpes-Côte d'Azur | 7 | 8.4 | 13.6 | 9 | 7 |
| Aix-en-Provence | Provence-Alpes-Côte d'Azur | 7 | 8.6 | 12.5 | 8 | 5 |
| Gap | Provence-Alpes-Côte d'Azur | 7 | 8.7 | 6.5 | 4 | 3 |
| Toulon | Provence-Alpes-Côte d'Azur | 7 | 8.4 | 13.5 | 4 | 3 |
| Perpignan | Occitanie | 7 | 8.1 | 14.2 | 7 | 3 |
| Bastia | Corse | 7 | 8.7 | 11.6 | 3 | 2 |
| Ajaccio | Corse | 7 | 8.7 | 13.0 | 2 | 2 |
| Carpentras | Provence-Alpes-Côte d'Azur | 7 | 8.4 | 11.4 | 2 | 2 |

**Conclusion.** The forecast gives 7 sunny days out of 7 in Provence, Corsica and
Roussillon; Draguignan and Marseille combine sun and the most outings this week.

## Q6. How do data availability and quality affect the recommendations?
*(P1: "How does the availability of urban data affect mood estimation and recommendations?")*

| Movies: step | Movies |
|---|---|
| raw movies (bronze) | 12,085 |
| removed: adult (official TMDB list and/or keywords) | 2,087 |
| kept in `dim_movie` | 9,998 |
| — mood from movie pipeline label | 6,884 |
| — mood from LLM second pass | 2,954 |
| — mood from genre rule | 26 |
| — still unknown | 134 |
| **recommendable movies** | **9,057** |

| Mood | Recommendable movies |
|---|---|
| TENSE | 3,741 |
| JOYFUL | 2,988 |
| MELANCHOLIC | 1,539 |
| CALM | 789 |

| Event category | Events | % | In the app |
|---|---|---|---|
| culture | 1,077 | 21.6 | recommended |
| work | 1,074 | 21.5 | **excluded** |
| music | 749 | 15.0 | recommended |
| other | 745 | 14.9 | recommended |
| sport | 466 | 9.3 | recommended |
| show | 364 | 7.3 | recommended |
| party | 251 | 5.0 | recommended |
| games | 194 | 3.9 | recommended |
| market | 64 | 1.3 | recommended |

Weather coverage: **300 / 300 cities** have a mood for each of the last 30 days.

**Conclusion.** Data quality decides what can be recommended: 17 % of the movie catalogue
was pornographic and had to be removed, and without the LLM second pass a third of the
remaining movies would have had no mood (recommendable movies 7,171 → 9,057). CALM stays
the scarcest mood (789 movies). For events, one in five is a professional event (job fair,
training) that does not fit "go out and have fun". Weather is complete for all cities.

## Q7. What does MoodFlix recommend?
The 2,000 requests are **simulated**, but the choices are made on real weather, cities and
movies, so the recommendation logic can be analysed. Simulated user behaviour (clicks,
ratings) is deliberately **not** analysed: it would only show the rules of the simulation.

| Target mood | Requests | % |
|---|---|---|
| JOYFUL | 820 | 41.0 |
| MELANCHOLIC | 563 | 28.2 |
| CALM | 380 | 19.0 |
| TENSE | 237 | 11.9 |

| Most suggested destination | Region | Times | % exact mood match |
|---|---|---|---|
| Ajaccio | Corse | 81 | 100 |
| Menton | Provence-Alpes-Côte d'Azur | 36 | 97 |
| Six-Fours-les-Plages | Provence-Alpes-Côte d'Azur | 32 | 91 |
| Marignane | Provence-Alpes-Côte d'Azur | 21 | 100 |
| Agde | Occitanie | 19 | 84 |

| Target mood | Most recommended movies (times) |
|---|---|
| CALM | The Wild Robot (364), Call Me by Your Name (347), About Time (301) |
| JOYFUL | Spider-Man: Into the Spider-Verse (322), Michael (315), Swapped (307) |
| MELANCHOLIC | The Help (299), Lion (224), Jojo Rabbit (219) |
| TENSE | Interstellar (116), Project Hail Mary (107), Inception (91) |

**Conclusion — two limits of the current algorithm (future work):**

1. **Low diversity.** *The Wild Robot* is proposed in 364 of the 380 CALM requests: the
   Bayesian score dominates the random term, so the best-rated films always win.
   Fix: sample among the top 50, or never repropose a movie already shown to a user.
2. **Rare moods concentrate on few destinations.** Few cities are TENSE on a given day
   (storm or strong wind), so windy Mediterranean coastal cities such as Ajaccio come
   back often (81 suggestions). Fix: suggest among the cities of the next 3–7 days, or
   add a distance / popularity criterion.
