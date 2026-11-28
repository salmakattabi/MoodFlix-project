-- SIMULATED users (the app has no real users yet), deterministic.
-- Home city chosen among the current top-N cities, proportionally to population.
-- Key 0 = not applicable.
with params as (
    select {{ var('sim_n_users') }}::int as n_users,
           '{{ var("sim_start_date") }}'::date as start_date
),

first_names(idx, user_name, gender) as (
    values (0,'Emma','F'),(1,'Lucas','M'),(2,'Chloé','F'),(3,'Hugo','M'),(4,'Inès','F'),(5,'Louis','M'),
           (6,'Léa','F'),(7,'Nathan','M'),(8,'Jade','F'),(9,'Adam','M'),(10,'Salma','F'),(11,'Yanis','M'),
           (12,'Manon','F'),(13,'Mehdi','M'),(14,'Camille','F'),(15,'Gabriel','M'),(16,'Sarah','F'),(17,'Noah','M'),
           (18,'Lina','F'),(19,'Arthur','M'),(20,'Zoé','F'),(21,'Rayan','M'),(22,'Alice','F'),(23,'Tom','M'),
           (24,'Yasmine','F'),(25,'Théo','M'),(26,'Mia','F'),(27,'Karim','M'),(28,'Anaïs','F'),(29,'Jules','M')
),

cities as (
    select insee_code, city_name, country_name,
           sum(population) over (order by population_rank) - population as cum_low,
           sum(population) over (order by population_rank)              as cum_high,
           sum(population) over ()                                      as total_pop
    from {{ ref('dim_city') }}
    where is_current_top_n
),

users as (
    select
        u                                                            as user_key,
        {{ sim_random("'user_city_' || u") }}                        as r_city,
        {{ sim_random("'user_age_' || u") }}                         as r_age,
        {{ sim_random("'user_name_' || u") }}                        as r_name,
        {{ sim_random("'user_signup_' || u") }}                      as r_signup
    from params, generate_series(1, (select n_users from params)) as u
)

select
    u.user_key,
    'U' || lpad(u.user_key::text, 4, '0')                           as user_id,
    fn.user_name,
    fn.gender,
    case
        when u.r_age < 0.30 then '18-24'
        when u.r_age < 0.65 then '25-34'
        when u.r_age < 0.83 then '35-44'
        when u.r_age < 0.93 then '45-54'
        else '55+'
    end                                                              as age_group,
    c.insee_code                                                     as home_insee_code,
    c.city_name                                                      as home_city_name,
    c.country_name                                                   as home_country,
    ((select start_date from params) - (1 + floor(u.r_signup * 180))::int) as signup_date,
    true                                                             as is_simulated
from users u
join first_names fn on fn.idx = floor(u.r_name * 30)::int
join cities c
  on u.r_city * c.total_pop >= c.cum_low
 and u.r_city * c.total_pop <  c.cum_high

union all

select 0, 'N/A', 'Not applicable', null, null, null, null, null, null, false
