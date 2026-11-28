-- Adult-content score of a text (title + overview).
--   strong, unambiguous terms   -> 2 points each
--   ambiguous terms (one alone can appear in a normal film: "pussy" cat in
--   Tom & Jerry, "hardcore" in Top Gear, "xXx" Vin Diesel, "porn" in a plot) -> 1 point each
-- A title is treated as adult when score >= 2, or score >= 1 and it has no genre.
{% macro adult_score(text_expr) -%}
(
  2 * (select count(distinct w[1]) from regexp_matches(lower({{ text_expr }}),
        '\m(cock|cocks|slut|sluts|creampie|creampies|gangbang|cumshot|cumshots|blowjob|blowjobs|handjob|handjobs|bukkake|dildo|dildos|milf|milfs|pornstar|pornstars|camgirl|camgirls|oversexed|xxx parody|porn parody)\M', 'g') w)
  + (select count(distinct w[1]) from regexp_matches(lower({{ text_expr }}),
        '\m(porn|porno|pornographic|xxx|horny|cum|anal|stepmom|stepsister|stepdaughter|orgy|orgies|fuck|fucking|fucked|tits|pussy|nympho|nymphos|whore|whores|erotica|hardcore|sex tape)\M', 'g') w)
)
{%- endmacro %}
