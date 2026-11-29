-- "City is feeling": the mood of each city for each day, from its weather.
-- Rules are applied IN ORDER, the first one that matches wins:
--   1. TENSE       : storm at any hour (WMO 95-99) OR wind >= 50 km/h OR max temp >= 35 °C
-- weather_group (shown to the user) = the sky of most of the day (see stg_weather_daily)
--   2. MELANCHOLIC : rain >= 2 mm OR sunshine < 1 h
--   3. JOYFUL      : sunshine >= 5 h AND rain < 1 mm
--   4. CALM        : everything else
select
    w.city_day_key,
    w.insee_code,
    c.city_name,
    c.region_name,
    w.weather_date,
    w.weather_group,
    w.temp_max_c,
    w.temp_min_c,
    w.precipitation_mm,
    w.sunshine_hours,
    w.wind_max_kmh,
    case
        when w.worst_weather_group = 'storm'          -- a storm at ANY hour
          or w.wind_max_kmh >= 50
          or w.temp_max_c >= 35                              then 'TENSE'
        when w.precipitation_mm >= 2
          or w.sunshine_hours < 1                            then 'MELANCHOLIC'
        when w.sunshine_hours >= 5
         and w.precipitation_mm < 1                          then 'JOYFUL'
        else 'CALM'
    end                                                       as city_mood_code,
    w.is_forecast
from {{ ref('stg_weather_daily') }} w
join {{ ref('stg_cities') }} c
  on c.insee_code = w.insee_code
