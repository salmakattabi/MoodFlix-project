-- A MOVIE row must point to a movie and no city; a CITY row to a city and no movie.
select recommendation_id
from {{ ref('fact_recommendation') }}
where (item_type = 'MOVIE' and (movie_key = 0 or recommended_city_key <> 0))
   or (item_type = 'CITY'  and (movie_key <> 0 or recommended_city_key = 0))
