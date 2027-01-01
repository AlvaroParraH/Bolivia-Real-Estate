{#
  Comparison key for a zone name: lower case, no accents, single spaces, and no leading
  'zona', 'barrio' or 'urbanización' ('Zona Achumani', 'ACHUMANI' and 'Achumani' all give
  'achumani').
#}
{% macro zone_key(expr) -%}
    trim(regexp_replace({{ normalize_place_key(expr) }}, '^(zona|barrio|urbanizacion|urb\\.?)\\s+', ''))
{%- endmacro %}

{#
  A zone name for display: trimmed, without a leading 'Zona' or 'Barrio', accents and case kept.
#}
{% macro zone_display_name(expr) -%}
    nullif(trim(regexp_replace(trim({{ expr }}), '^(zona|barrio)\\s+', '', 1, 0, 'i')), '')
{%- endmacro %}

{#
  Key of dim_zone: a hash of department, municipality and the comparison form of the zone name.
  Missing parts count as '', so listings with no zone share one row per municipality.
#}
{% macro zone_dimension_key(department, municipality, zone_name) -%}
    md5(
        coalesce({{ department }}, '') || '|' || coalesce({{ municipality }}, '') || '|'
        || coalesce({{ zone_key(zone_name) }}, '')
    )
{%- endmacro %}
