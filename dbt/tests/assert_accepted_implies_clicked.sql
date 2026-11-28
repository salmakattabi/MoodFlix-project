-- You cannot watch / visit what you did not click, and only accepted items are rated.
select recommendation_id
from {{ ref('fact_recommendation') }}
where (is_accepted = 1 and is_clicked = 0)
   or (user_rating is not null and is_accepted = 0)
