-- One row per upcoming event (latest daily fetch only), cleaned and classified.
-- * status / attendance mode are JSON stored as text: we read their numeric id
--   (the text of the label changes from one event to another)
-- * keeps only events that are scheduled (1) or re-scheduled (2): not postponed (4),
--   full (5) or cancelled (6), and that happen on site (1) or mixed (3), not online (2)
-- * category = first matching keyword group, looked up in title + keywords + description
with latest as (
    select *
    from {{ source('bronze', 'events_raw') }}
    where fetch_date = (select max(fetch_date) from {{ source('bronze', 'events_raw') }})
),

parsed as (
    select
        event_uid,
        insee_code,
        fetch_date,
        payload->>'title_fr'                                        as title,
        nullif(payload->>'description_fr', '')                      as short_description,
        coalesce((select string_agg(k, ', ')
                  from jsonb_array_elements_text(
                      case when jsonb_typeof(payload->'keywords_fr') = 'array'
                           then payload->'keywords_fr' else '[]'::jsonb end) k), '') as keywords,
        (payload->>'firstdate_begin')::timestamptz                  as starts_at,
        (payload->>'lastdate_end')::timestamptz                     as ends_at,
        payload->>'daterange_fr'                                    as date_label_fr,
        payload->>'location_name'                                   as venue_name,
        payload->>'location_address'                                as venue_address,
        (payload->'location_coordinates'->>'lat')::numeric(9,6)     as latitude,
        (payload->'location_coordinates'->>'lon')::numeric(9,6)     as longitude,
        payload->>'conditions_fr'                                   as conditions,
        payload->>'canonicalurl'                                    as event_url,
        payload->>'image'                                           as image_url,
        ((payload->>'status')::jsonb->>'id')::int                   as status_id,
        ((payload->>'attendancemode')::jsonb->>'id')::int           as attendance_mode_id
    from latest
),

classified as (
    select
        p.*,
        lower(p.title || ' ' || p.keywords || ' ' || coalesce(p.short_description, '')) as search_text
    from parsed p
)

select
    event_uid,
    insee_code,
    title,
    short_description,
    keywords,
    case
        -- professional events (jobs, training, business): NOT recommended by MoodFlix
        -- (keywords stay in French: the events are written in French)
        when search_text ~ '\m(recrutement|recrute|emploi|emplois|intérim|interim|alternance|apprentissage|formation|formations|métier|métiers|metier|metiers|forum|séminaire|seminaire|insertion|orientation|entreprise|entreprises|entrepreneur|entrepreneuriat|entrepreneuriale|reprise d''entreprise|job|jobs|carrière|carriere|candidature|cv|permanence|salon professionnel|webinaire|industrie|french tech|startup|startups|start-up|networking|business|b2b)\M'
            then 'work'
        when search_text ~ '\m(match|matchs|foot|football|rugby|basket|basketball|handball|volley|tennis|marathon|semi-marathon|trail|tournoi|cyclisme|natation|sport|sports|sportif|sportive|championnat|ligue 1|course à pied|course a pied|randonnée|randonnee|yoga|escalade|patinoire)\M'
            then 'sport'
        when search_text ~ '\m(concert|concerts|musique|musiques|musical|musicale|jazz|rock|blues|rap|hip-hop|hip hop|électro|electro|techno|house|breakbeat|dj|chorale|orchestre|symphonique|opéra|opera|indie|pop|folk|chanson|chansons|récital|recital|fanfare)\M'
            then 'music'
        when search_text ~ '\m(théâtre|theatre|spectacle|spectacles|humour|humoriste|stand-up|stand up|comédie|comedie|farce|tragédie|tragedie|tragique|pièce|piece|cabaret|cirque|danse|magie|magicien|clown|impro|improvisation|one-man-show|marionnettes|conte|contes)\M'
            then 'show'
        when search_text ~ '\m(jeu|jeux|jeu de piste|échecs|echecs|quiz|blind test|karaoké|karaoke|escape game|apéro|apero|speed dating|ludothèque|ludotheque|convivialité|convivialite|convivial|conviviale|repas|bricol|bricolage|conversation|stammtisch|troc|trocs)\M'
            then 'games'
        when search_text ~ '\m(fête|fete|fêtes|fetes|festival|festivals|carnaval|soirée|soiree|bal|lumière|lumiere|lumières|lumieres|illumination|illuminations|marché de noël|marche de noel|noël|noel|guinguette|réveillon|reveillon)\M'
            then 'party'
        when search_text ~ '\m(marché|marche|marchés|marches|brocante|vide-grenier|vide grenier|braderie|salon|dégustation|degustation|vins|vin|artisanal|artisans|producteurs)\M'
            then 'market'
        when search_text ~ '\m(exposition|expositions|expo|musée|musee|vernissage|visite|visites|patrimoine|galerie|conférence|conference|débat|debat|atelier|ateliers|lecture|projection|cinéma|cinema|photographie|photographe|photographies|photo|photos|art|arts|artiste|artistes|collection|œuvre|œuvres|oeuvre|oeuvres|peinture|sculpture|dessin|histoire|mémoire|mémoires|bibliothèque|médiathèque|mediatheque)\M'
            then 'culture'
        else 'other'
    end                                                    as category,
    starts_at,
    ends_at,
    (starts_at at time zone 'Europe/Paris')                as starts_at_local,
    (ends_at   at time zone 'Europe/Paris')                as ends_at_local,
    date_label_fr,
    venue_name,
    venue_address,
    latitude,
    longitude,
    conditions,
    coalesce(conditions ilike '%gratuit%' or keywords ilike '%gratuit%', false) as is_free,
    event_url,
    image_url,
    status_id,
    fetch_date
from classified
where status_id in (1, 2)
  and coalesce(attendance_mode_id, 1) in (1, 3)
