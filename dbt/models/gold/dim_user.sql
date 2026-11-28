select
    user_key,
    user_id,
    user_name,
    age_group,
    home_city_name,
    home_country
from {{ ref('demo_users') }}
