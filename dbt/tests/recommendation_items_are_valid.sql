select request_id, item_seq
from {{ ref('fact_recommendation') }}
where item_type not in ('movie', 'city')
   or (item_type = 'movie' and (movie_key is null or recommended_city_key is not null or recommended_city_mood_key is not null))
   or (item_type = 'city' and (movie_key is not null or recommended_city_key is null
                              or recommended_city_key = current_city_key
                              or recommended_city_mood_key is distinct from target_mood_key))
