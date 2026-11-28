select r.request_id
from {{ ref('demo_recommendation_requests') }} r
where not exists (
    select 1 from {{ ref('fact_recommendation') }} f where f.request_id = r.request_id
)
