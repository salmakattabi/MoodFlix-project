-- WMO weather code -> simple sky group used by the app and the fact table
{% macro weather_group(code) %}
    case
        when {{ code }} in (0, 1)                         then 'clear'
        when {{ code }} in (2, 3)                         then 'cloudy'
        when {{ code }} in (45, 48)                       then 'fog'
        when {{ code }} between 51 and 57                 then 'drizzle'
        when {{ code }} between 61 and 67
          or {{ code }} between 80 and 82                 then 'rain'
        when {{ code }} between 71 and 77
          or {{ code }} between 85 and 86                 then 'snow'
        when {{ code }} between 95 and 99                 then 'storm'
        else 'unknown'
    end
{% endmacro %}
