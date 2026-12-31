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
