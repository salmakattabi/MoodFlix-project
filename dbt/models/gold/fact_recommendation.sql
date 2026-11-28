-- A request is ranked once. Later warehouse refreshes keep its original results.
{{ config(materialized='incremental', incremental_strategy='append', full_refresh=false,
          post_hook="{{ install_live_recommendations() }}",
          indexes=[{'columns': ['request_id', 'item_seq'], 'unique': true}]) }}

{% set requests %}
    select * from {{ ref('demo_recommendation_requests') }} r
    {% if is_incremental() %}
    where not exists (select 1 from {{ this }} f where f.request_id = r.request_id)
    {% endif %}
{% endset %}
{{ recommend_items(requests) }}
