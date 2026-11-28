-- Deterministic pseudo-random number in [0, 1) from a text seed.
-- Same seed -> same number on every run (re-running dbt gives identical results).
{% macro sim_random(seed_expr) -%}
(abs(hashtext({{ seed_expr }})::bigint) % 1000000) / 1000000.0
{%- endmacro %}
