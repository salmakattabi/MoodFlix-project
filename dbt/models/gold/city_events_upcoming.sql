-- Events to show in the app, for the user's city or the city we suggest to visit.
-- One row per event.
-- * professional events (category 'pro': jobs, training...) are NOT recommended
-- * display_rank orders the events of a city for the app: one-off events of the
--   coming days first, then long-running ones (exhibitions open for months)
-- * the sarcastic punchline is chosen DETERMINISTICALLY from the event uid
--   (same event -> same sentence on every run: re-runs give identical results)
with events as (
    select
        e.*,
        (e.ends_at_local::date - e.starts_at_local::date) <= 1   as is_one_off,
        e.starts_at_local::date < current_date                    as is_ongoing
    from {{ ref('stg_events') }} e
    where e.ends_at >= now()                                      -- not finished yet
),

punchlines as (
    select category, punchline_id, punchline,
           count(*) over (partition by category) as n_in_category
    from {{ ref('event_punchlines') }}
)

select
    e.event_uid,
    c.city_key,
    e.insee_code,
    c.city_name,
    e.title,
    e.short_description,
    e.category,
    cat.category_label,
    cat.emoji,
    cat.event_mood_code,
    replace(p.punchline, '{city}', c.city_name)                   as punchline,
    e.starts_at_local,
    e.ends_at_local,
    -- English label for the app (Postgres to_char gives English names):
    -- one-off "Sat 28 Nov, 19:00", long-running "15 Oct – 16 Jan 2027"
    case
        when e.is_one_off then to_char(e.starts_at_local, 'Dy DD Mon, HH24:MI')
        else to_char(e.starts_at_local, 'DD Mon') || ' – ' || to_char(e.ends_at_local, 'DD Mon YYYY')
    end                                                           as date_label,
    e.date_label_fr,
    greatest((e.starts_at_local::date - current_date), 0)        as days_until_start,
    (e.starts_at_local::date <= current_date + 6)                 as is_this_week,
    e.is_one_off,
    e.is_ongoing,
    row_number() over (
        partition by e.insee_code
        order by e.is_one_off desc, e.is_ongoing, e.starts_at_local, e.event_uid
    )                                                             as display_rank,
    e.venue_name,
    e.venue_address,
    e.latitude,
    e.longitude,
    e.is_free,
    e.event_url,
    e.image_url
from events e
join {{ ref('dim_city') }} c
  on c.insee_code = e.insee_code
join {{ ref('event_categories') }} cat
  on cat.category = e.category
 and cat.is_recommended
join punchlines p
  on p.category = e.category
 and p.punchline_id = 1 + (abs(hashtext(e.event_uid)) % p.n_in_category)
