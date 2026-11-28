{% macro install_live_recommendations() %}
    {% set request_sql %}
        select p_request as request_id, p_day as request_date, p_user as user_id,
               p_city as current_city_id, p_mode as reco_mode, p_mood as user_mood
    {% endset %}
    create or replace procedure gold.recommend(
        p_request text, p_day date, p_user text, p_city text, p_mode text, p_mood text
    ) language sql as $procedure$
        insert into {{ this }}
        (request_id, item_seq, item_type, reco_mode, weather_group, date_key, user_key,
         current_city_key, city_mood_key, user_mood_key, target_mood_key, movie_key,
         recommended_city_key, recommended_city_mood_key, rank_in_type, recommendation_count,
         match_score, is_clicked, is_accepted, user_rating)
        {{ recommend_items(request_sql) }}
    $procedure$
{% endmacro %}
