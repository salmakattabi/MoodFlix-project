-- Shared mood vocabulary (5 fixed rows, from seeds/moods.csv).
-- Role-playing dimension: city mood, user mood, target mood, recommended city mood.
select
    mood_key::smallint          as mood_key,
    mood_code,
    mood_label,
    mood_description,
    valence,
    energy,
    is_good_mood::boolean       as is_good_mood,
    opposite_mood_code,
    typical_weather,
    typical_genres
from {{ ref('moods') }}
