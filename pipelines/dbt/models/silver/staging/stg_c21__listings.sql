-- Century 21 listings, cleaned: one row per listing per scrape time (INSERT_DATETIME).
-- Column layout shared by all stg_<source>__listings models so they can be unioned later.
-- Raw Bronze columns are prefixed with "bronze." where a cleaned column reuses the name.

with bronze as (

    select * from {{ source('bronze', 'raw_c21_listings') }}

),

typed as (

    select
        'c21' as source,
        nullif(trim(bronze.property_id), '') as listing_id,
        bronze._batch_id as batch_id,
        convert_timezone('UTC', bronze.insert_datetime)::timestamp_ntz as scraped_at_utc,

        {{ normalize_department('bronze.city') }} as department,
        nullif(trim(bronze.location), '') as location_text,

        nullif(trim(bronze.property_type), '') as property_type_raw,
        case
            when
                bronze.property_type ilike '%departamento%'
                or bronze.property_type ilike '%penthouse%'
                then 'departamento'
            when bronze.property_type ilike '%casa%' then 'casa'
            when
                bronze.property_type ilike '%terreno%'
                or bronze.property_type ilike '%lote%'
                then 'terreno'
            when bronze.property_type is not null then 'otro'
        end as property_type,
        case
            when bronze.property_type ilike '%venta%' then 'venta'
            when
                bronze.property_type ilike '%renta%'
                or bronze.property_type ilike '%alquiler%'
                then 'alquiler'
            when bronze.property_type ilike '%anticr%' then 'anticretico'
        end as operation,

        nullif(trim(bronze.price_text), '') as price_text,
        bronze.price_amount,
        case
            when bronze.price_amount is null then null
            when bronze.price_text ilike '%usd%' or contains(bronze.price_text, '$') then 'USD'
            when regexp_like(bronze.price_text, '.*(^|[^a-z])(bs|bob)([^a-z]|$).*', 'i') then 'BOB'
        end as price_currency,

        nullif(bronze.land_m2, 0) as land_m2,
        nullif(bronze.construction_m2, 0) as built_m2,
        bronze.bedrooms,
        bronze.bathrooms,
        bronze.parking_spaces,

        nullif(trim(bronze.title), '') as title,
        nullif(trim(bronze.url), '') as url,
        nullif(trim(bronze.thumbnail_url), '') as thumbnail_url,

        bronze._source_file as source_file,
        bronze._file_row_number as source_file_row_number,
        bronze._loaded_at as loaded_at

    from bronze

),

deduplicated as (

    -- One row per listing per scrape time. Repeats (e.g. a reloaded file) hold the same listing
    -- data, so any row will do; only source_file / source_file_row_number may differ.
    -- Rows without an id are kept so the not_null test on listing_id reports them.
    select * from typed
    qualify
        listing_id is null
        or row_number() over (partition by listing_id, scraped_at_utc order by null) = 1

),

priced as (

    select
        *,
        case price_currency
            when 'USD' then price_amount
            when 'BOB' then round(price_amount / {{ var('usd_bob_rate') }}, 2)
        end as price_usd
    from deduplicated

),

flagged as (

    select
        *,
        -- Placeholder or mis-entered prices (e.g. 1 USD sales, sale prices listed as rent).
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
        -- Areas below min_area_m2 are placeholders (e.g. 1 m2); built areas above max_built_m2
        -- are entry errors. Land (terreno) has no upper bound.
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

select * from final
