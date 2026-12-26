{#
  Shared logic for the stg_<source>__listings models, so every source prices and flags
  listings the same way and ends with the same column layout (they are unioned later).
#}

{#
  Lowercase a place label, drop accents and turn dashes/underscores/runs of spaces into one space,
  so 'santa-cruz-de-la-sierra' and 'Santa Cruz de la Sierra' give the same key.
#}
{% macro normalize_place_key(expr) -%}
    regexp_replace(translate(lower(trim({{ expr }})), 'áéíóúüñ', 'aeiouun'), '[-_ ]+', ' ')
{%- endmacro %}

{#
  Map an operation label ('Venta', 'Alquiler', 'Anticrético', 'Renta') to venta, alquiler or
  anticretico. Anything else gives NULL.
#}
{% macro normalize_operation(expr) -%}
    case
        when trim({{ expr }}) ilike 'venta%' then 'venta'
        when trim({{ expr }}) ilike 'alquiler%' or trim({{ expr }}) ilike 'renta%' then 'alquiler'
        when trim({{ expr }}) ilike 'anticr%' then 'anticretico'
    end
{%- endmacro %}

{#
  One yes/no item of a JSON checklist (VARIANT object of filled-in items, e.g. C21 features):
  NULL when there is no checklist at all, FALSE when the item is missing or unticked.
#}
{% macro checklist_flag(features, key) -%}
    case when {{ features }} is not null then coalesce(try_to_boolean({{ features }}['{{ key }}']::varchar), false) end
{%- endmacro %}

{#
  One amenity of a JSON array of amenity names (VARIANT, e.g. RE/MAX and Firmacasas features).
  `name` is written lower case without accents ('parqueo subterraneo'); the array is matched the
  same way, so 'Parqueo subterráneo' matches. NULL when the array is missing or empty (the agent
  filled nothing in, so "no" cannot be told from "not stated"), else TRUE or FALSE.
#}
{% macro amenity_flag(features, name) -%}
    case
        when array_size({{ features }}) > 0
            then contains({{ normalize_place_key(features ~ '::varchar') }}, '"{{ name }}"')
    end
{%- endmacro %}

{#
  CTEs priced, flagged and final over a relation that already has the typed source columns
  (listing_id ... loaded_at, see stg_c21__listings). The model ends with: select * from final.
  - price_usd: BOB converted at var usd_bob_rate.
  - is_price_plausible: FALSE for likely placeholder or mis-entered prices (vars min_sale_price_usd,
    min_rent_price_usd, max_rent_price_usd); NULL when there is no price.
  - price_usd_per_m2: land area for terreno, built area otherwise; only when the price is plausible
    and the area is at least min_area_m2 and, for built area, at most max_built_m2.
#}
{% macro listings_enrichment_ctes(relation) -%}
priced as (

    select
        *,
        case price_currency
            when 'USD' then price_amount
            when 'BOB' then round(price_amount / {{ var('usd_bob_rate') }}, 2)
        end as price_usd
    from {{ relation }}

),

flagged as (

    select
        *,
        case
            when price_usd is null then null
            when operation = 'venta' and price_usd < {{ var('min_sale_price_usd') }} then false
            when
                operation = 'alquiler'
                and (
                    price_usd < {{ var('min_rent_price_usd') }}
                    or price_usd > {{ var('max_rent_price_usd') }}
                )
                then false
            else true
        end as is_price_plausible,
        case when property_type = 'terreno' then land_m2 else built_m2 end as area_for_price_m2
    from priced

),

final as (

    select
        source,
        listing_id,
        batch_id,
        scraped_at_utc,
        department,
        location_text,
        property_type,
        operation,
        property_type_raw,
        price_text,
        price_amount,
        price_currency,
        price_usd,
        is_price_plausible,
        land_m2,
        built_m2,
        case
            when
                is_price_plausible
                and area_for_price_m2 >= {{ var('min_area_m2') }}
                and (property_type = 'terreno' or area_for_price_m2 <= {{ var('max_built_m2') }})
                then round(price_usd / area_for_price_m2, 2)
        end as price_usd_per_m2,
        bedrooms,
        bathrooms,
        parking_spaces,
        title,
        url,
        thumbnail_url,
        source_file,
        source_file_row_number,
        loaded_at
    from flagged

)
{%- endmacro %}
