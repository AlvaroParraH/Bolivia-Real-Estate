{#
  Map a department label as a source writes it (slug, accents, spacing or case vary)
  to its official name. Returns NULL for anything that is not one of Bolivia's nine departments.
  Examples: 'santa-cruz' -> 'Santa Cruz', 'potosi' -> 'Potosí', 'La Paz' -> 'La Paz'.
#}
{% macro normalize_department(expr) -%}
    case regexp_replace(translate(lower(trim({{ expr }})), 'áéíóú', 'aeiou'), '[-_ ]+', ' ')
        when 'chuquisaca' then 'Chuquisaca'
        when 'la paz' then 'La Paz'
        when 'cochabamba' then 'Cochabamba'
        when 'oruro' then 'Oruro'
        when 'potosi' then 'Potosí'
        when 'tarija' then 'Tarija'
        when 'santa cruz' then 'Santa Cruz'
        when 'beni' then 'Beni'
        when 'pando' then 'Pando'
    end
{%- endmacro %}
