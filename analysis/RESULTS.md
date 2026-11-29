# Analytical queries and results

Queries: [`queries.sql`](queries.sql). Results computed on **29/11/2026** on the real
warehouse (300 cities, 30 days of weather history, 10,012 movies, 4,799 upcoming events).

The business questions were **rewritten for Project 2**: the scope moved from Lyon only
to the **300 largest cities of metropolitan France**, and events were added. Each question
keeps the spirit of a Project 1 question (in brackets).

Run them:

```
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()
Get-Content analysis\queries.sql | docker compose exec -T warehouse psql -P pager=off -U moodflix -d moodflix
```

---

## Q1. What is the mood of French cities today, and which regions are the happiest?
*(P1: "What is the overall mood of Lyon at a given time?")*

| Mood | Cities | % |
|---|---|---|
| MELANCHOLIC | 206 | 68.7 |
| JOYFUL | 60 | 20.0 |
| CALM | 34 | 11.3 |

| Region | Cities | % JOYFUL | % MELANCHOLIC |
|---|---|---|---|
| Provence-Alpes-Côte d'Azur | 30 | 100.0 | 0.0 |
| Bretagne | 7 | 100.0 | 0.0 |
| Occitanie | 17 | 52.9 | 35.3 |
| Normandie | 8 | 37.5 | 62.5 |
| Auvergne-Rhône-Alpes | 31 | 29.0 | 0.0 |
| Île-de-France | 120 | 0.0 | 100.0 |
| Hauts-de-France | 22 | 0.0 | 90.9 |
| Nouvelle-Aquitaine | 21 | 0.0 | 90.5 |
| Grand Est | 15 | 0.0 | 66.7 |
| Pays de la Loire | 12 | 0.0 | 100.0 |
| Centre-Val de Loire | 8 | 0.0 | 100.0 |
| Bourgogne-Franche-Comté | 7 | 0.0 | 85.7 |

**Conclusion.** On 29/11/2026, a grey day over most of France, 2 cities out of 3 are
MELANCHOLIC (all of Île-de-France, Pays de la Loire and Centre-Val de Loire). Only
Provence and Brittany are fully JOYFUL. The mood of a city changes quickly with the
weather: the day before, 9 cities out of 10 were JOYFUL.

## Q2. Which weather factors drive the city mood? (last 30 days)
*(P1: "What are the most influential urban factors for estimating Lyon's mood?")*

| Mood | City-days | Sun (h) | Rain (mm) | Wind (km/h) | Max temp (°C) | Most frequent sky |
|---|---|---|---|---|---|---|
| JOYFUL | 3,713 | 7.8 | 0.1 | 14.6 | 12.4 | cloudy |
| MELANCHOLIC | 2,931 | 2.0 | 8.1 | 19.3 | 12.2 | cloudy |
| CALM | 2,232 | 3.6 | 0.4 | 15.1 | 11.1 | cloudy |
| TENSE | 124 | 3.2 | 16.4 | 24.1 | 15.3 | rain |

**Conclusion.** Sunshine and rain separate the moods; wind and heavy rain define TENSE
days (rare in November: 1.4 % of city-days). Temperature barely differs between moods,
which justifies having no temperature condition for JOYFUL in winter. The sky of the day
(most frequent sky of the daytime hours) is *cloudy* for the three main moods in November:
the sky category alone cannot tell a JOYFUL day from a MELANCHOLIC one, which is why the
mood rules use the amounts of sunshine and rain. (The moods are computed from these
variables, so this table describes how the rules behave on real weather rather than an
independent finding.)

## Q3. Happiest and gloomiest large cities over the last 30 days (50 largest cities)

| Ranking | City | Region | % JOYFUL days | % MELANCHOLIC days | Sun (h/day) |
|---|---|---|---|---|---|
| happiest | Perpignan | Occitanie | 77 | 3 | 7.1 |
| happiest | Marseille | Provence-Alpes-Côte d'Azur | 67 | 23 | 7.5 |
| happiest | Montpellier | Occitanie | 63 | 30 | 5.8 |
| happiest | Toulon | Provence-Alpes-Côte d'Azur | 57 | 27 | 6.8 |
| happiest | Aix-en-Provence | Provence-Alpes-Côte d'Azur | 57 | 13 | 6.2 |
| gloomiest | Dijon | Bourgogne-Franche-Comté | 30 | 57 | 4.2 |
| gloomiest | Mulhouse | Grand Est | 30 | 53 | 3.3 |
| gloomiest | Besançon | Bourgogne-Franche-Comté | 37 | 53 | 4.3 |
| gloomiest | Grenoble | Auvergne-Rhône-Alpes | 30 | 53 | 4.6 |
| gloomiest | Metz | Grand Est | 43 | 50 | 4.1 |

**Conclusion.** The Mediterranean arc (Perpignan, Marseille, Montpellier, Toulon,
Aix-en-Provence) was the happiest this month; the north-east and centre-east (Dijon,
Mulhouse, Besançon, Grenoble, Metz) the gloomiest.

## Q4. Movies matching the current mood of a city, and movies of the opposite mood (Lyon)
*(P1: "Which movies best reflect / do not match Lyon's current mood?")*

Lyon is CALM today, so its opposite is TENSE (ranking: Bayesian TMDB rating).

| Relation | Mood | Movie | Year | Rating | Votes | Mood source |
|---|---|---|---|---|---|---|
| matches Lyon | CALM | The Wild Robot | 2024 | 8.3 | 6,738 | labeled |
| matches Lyon | CALM | Call Me by Your Name | 2017 | 8.1 | 13,000 | labeled |
| matches Lyon | CALM | About Time | 2013 | 7.9 | 9,583 | labeled |
| matches Lyon | CALM | The King's Speech | 2010 | 7.7 | 9,590 | labeled |
| matches Lyon | CALM | Remarkably Bright Creatures | 2026 | 8.4 | 973 | labeled |
| opposite | TENSE | Interstellar | 2014 | 8.5 | 41,521 | llm_title |
| opposite | TENSE | Project Hail Mary | 2026 | 8.6 | 8,353 | labeled |
| opposite | TENSE | Inception | 2010 | 8.4 | 40,455 | labeled |
| opposite | TENSE | Whiplash | 2014 | 8.4 | 17,245 | labeled |
| opposite | TENSE | Spider-Man: Brand New Day | 2026 | 8.5 | 5,662 | labeled |

**Conclusion.** The Bayesian ranking favours well-known, well-rated films; a movie
labeled by the LLM second pass (*Interstellar*, left `unknown` by the first labeler)
now tops the TENSE list.

## Q5. Where to go this week for a JOYFUL mood, and what to do there? (forecast + events)

| City | Region | JOYFUL days (/7) | Sun (h/day) | Max temp (°C) | Events this week | Joyful events |
|---|---|---|---|---|---|---|
| Draguignan | Provence-Alpes-Côte d'Azur | 7 | 8.3 | 12.1 | 55 | 19 |
| Marseille | Provence-Alpes-Côte d'Azur | 7 | 8.1 | 13.7 | 48 | 16 |
| Avignon | Provence-Alpes-Côte d'Azur | 7 | 7.4 | 12.3 | 17 | 9 |
| Montpellier | Occitanie | 7 | 7.5 | 12.6 | 10 | 6 |
| Aix-en-Provence | Provence-Alpes-Côte d'Azur | 7 | 7.9 | 12.7 | 7 | 5 |
| Arles | Provence-Alpes-Côte d'Azur | 7 | 7.8 | 12.7 | 11 | 5 |
| Gap | Provence-Alpes-Côte d'Azur | 7 | 8.1 | 7.4 | 4 | 3 |
| Toulon | Provence-Alpes-Côte d'Azur | 7 | 7.7 | 13.7 | 4 | 3 |
| Carpentras | Provence-Alpes-Côte d'Azur | 7 | 8.0 | 12.0 | 2 | 2 |
| Istres | Provence-Alpes-Côte d'Azur | 7 | 7.9 | 12.9 | 3 | 2 |

**Conclusion.** The forecast gives 7 sunny days out of 7 in Provence and around
Montpellier; Draguignan and Marseille combine sun and the most outings this week.

## Q6. How do data availability and quality affect the recommendations?
*(P1: "How does the availability of urban data affect mood estimation and recommendations?")*

| Movies: step | Movies |
|---|---|
| raw movies (bronze) | 12,099 |
| removed: adult (official TMDB list and/or keywords) | 2,087 |
| kept in `dim_movie` | 10,012 |
| — mood from movie pipeline label | 6,892 |
| — mood from LLM second pass | 2,954 |
| — mood from genre rule | 28 |
| — still unknown | 138 |
| **recommendable movies** | **9,067** |

| Mood | Recommendable movies |
|---|---|
| TENSE | 3,742 |
| JOYFUL | 2,997 |
| MELANCHOLIC | 1,539 |
| CALM | 789 |

| Event category | Events | % | In the app |
|---|---|---|---|
| work | 1,058 | 22.0 | **excluded** |
| culture | 1,010 | 21.0 | recommended |
| other | 719 | 15.0 | recommended |
| music | 624 | 13.0 | recommended |
| sport | 590 | 12.3 | recommended |
| show | 349 | 7.3 | recommended |
| party | 203 | 4.2 | recommended |
| games | 185 | 3.9 | recommended |
| market | 61 | 1.3 | recommended |

Weather coverage: **300 / 300 cities** have a mood for each of the last 30 days.

**Conclusion.** Data quality decides what can be recommended: 17 % of the movie catalogue
was pornographic and had to be removed, and the LLM second pass gave a mood to 2,954
movies that the first labeler had left `unknown` (almost a third of the kept movies).
CALM stays the scarcest mood (789 movies). For events, more than one in five is a
professional event (job fair, training) that does not fit "go out and have fun".
Weather is complete for all cities.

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

**Conclusion: two limits of the current algorithm (future work).**

1. **Low diversity.** *The Wild Robot* is proposed in 364 of the 380 CALM requests: the
   Bayesian score dominates the random term, so the best-rated films always win.
   Fix: sample among the top 50, or never repropose a movie already shown to a user.
2. **Rare moods concentrate on few destinations.** Few cities are TENSE on a given day
   (storm or strong wind), so windy Mediterranean coastal cities such as Ajaccio come
   back often (81 suggestions). Fix: suggest among the cities of the next 3–7 days, or
   add a distance / popularity criterion.
