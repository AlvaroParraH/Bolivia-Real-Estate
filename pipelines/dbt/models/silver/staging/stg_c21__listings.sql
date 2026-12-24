-- Century 21 listings, cleaned: one row per listing per scrape batch.
-- Column layout shared by all stg_<source>__listings models so they can be unioned later.

with source as (

    select * from {{ source('bronze', 'raw_c21_listings') }}

),

typed as (

    select
        'c21' as source,
        nullif(trim(property_id), '') as listing_id,
        _batch_id as batch_id,
        convert_timezone('UTC', insert_datetime)::timestamp_ntz as scraped_at_utc,

        {{ normalize_department('city') }} as department,
        nullif(trim(location), '') as location_text,

        nullif(trim(property_type), '') as property_type_raw,
        case
            when property_type ilike '%departamento%' or property_type ilike '%penthouse%' then 'departamento'
            when property_type ilike '%casa%' then 'casa'
            when property_type ilike '%terreno%' or property_type ilike '%lote%' then 'terreno'
            when property_type is not null then 'otro'
        end as property_type,
        case
            when property_type ilike '%venta%' then 'venta'
            when property_type ilike '%renta%' or property_type ilike '%alquiler%' then 'alquiler'
            when property_type ilike '%anticr%' then 'anticretico'
        end as operation,

        nullif(trim(price_text), '') as price_text,
        price_amount,
        case
            when price_amount is null then null
            when price_text ilike '%usd%' or contains(price_text, '$') then 'USD'
            when regexp_like(price_text, '.*(^|[^a-z])(bs|bob)([^a-z]|$).*', 'i') then 'BOB'
        end as price_currency,

        nullif(land_m2, 0) as land_m2,
        nullif(construction_m2, 0) as built_m2,
        bedrooms,
        bathrooms,
        parking_spaces,

        nullif(trim(title), '') as title,
        url,
        thumbnail_url,

        _source_file as source_file,
        _file_row_number as source_file_row_number,
        _file_last_modified,
        _loaded_at as loaded_at

    from source

),

priced as (

    select
        *,
        case price_currency
            when 'USD' then price_amount
            when 'BOB' then round(price_amount / {{ var('usd_bob_rate') }}, 2)
        end as price_usd
    from typed

),

flagged as (

    select
        *,
        -- Placeholder or mis-entered prices (e.g. 1 USD sales, sale prices listed as rent).
        case
            when price_usd is null then null
            when operation = 'venta' and price_usd < {{ var('min_sale_price_usd') }} then false
            when operation = 'alquiler'
                and (price_usd < {{ var('min_rent_price_usd') }} or price_usd > {{ var('max_rent_price_usd') }}) then false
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
            when is_price_plausible
                and (property_type = 'terreno' or built_m2 <= {{ var('max_built_m2') }})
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
    -- A listing should appear once per batch; keep the row from the newest file if a batch was reloaded.
    qualify row_number() over (
        partition by listing_id, batch_id
        order by _file_last_modified desc, source_file desc, source_file_row_number
    ) = 1

)

select * from final
