-- By default dbt names schemas "<target>_<custom>" (e.g. public_silver).
-- We want exactly "silver" / "gold", so we use the custom name as-is.
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
