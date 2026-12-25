-- ALFA Inmobiliaria listings, cleaned: one row per listing per scrape time (INSERT_DATETIME).
-- Same column layout as the other stg_<source>__listings models.
-- ALFA cards show a single unlabeled area: used as land area for terreno, built area otherwise.
-- A listing offered for several operations ('Venta / Alquiler') keeps the first one; PRICE_AMOUNT
-- and CURRENCY are that first operation's price.

with bronze as (

    select * from {{ source('bronze', 'raw_alfa_listings') }}

),

typed as (

    select
        'alfa' as source,
        nullif(trim(bronze.property_id), '') as listing_id,
        bronze._batch_id as batch_id,
        convert_timezone('UTC', bronze.insert_datetime)::timestamp_ntz as scraped_at_utc,

        {{ normalize_department('bronze.city') }} as department,
        nullif(trim(bronze.location), '') as location_text,

        nullif(trim(bronze.property_type), '') as property_type_raw,
        case
            when bronze.property_type = 'Departamento' then 'departamento'
            when bronze.property_type = 'Casa' then 'casa'
            when bronze.property_type = 'Terreno' then 'terreno'
            when bronze.property_type is not null then 'otro'
        end as property_type,
        {{ normalize_operation("split_part(bronze.transaction_type, '/', 1)") }} as operation,

        nullif(trim(bronze.price_text), '') as price_text,
        bronze.price_amount,
        case
            when bronze.price_amount is null then null
            when upper(trim(bronze.currency)) = 'USD' then 'USD'
            when upper(trim(bronze.currency)) in ('BOB', 'BS', 'BS.') then 'BOB'
        end as price_currency,

        -- 999,999.99 is a placeholder area.
        case
            when bronze.property_type = 'Terreno' and bronze.area_m2 > 0 and bronze.area_m2 < 999999
                then bronze.area_m2
        end as land_m2,
        case
            when bronze.property_type != 'Terreno' and bronze.area_m2 > 0 and bronze.area_m2 < 999999
                then bronze.area_m2
        end as built_m2,
        bronze.bedrooms,
        bronze.bathrooms,
        null::number as parking_spaces,

        nullif(trim(bronze.title), '') as title,
        nullif(trim(bronze.url), '') as url,
        nullif(trim(bronze.thumbnail_url), '') as thumbnail_url,

        bronze._source_file as source_file,
        bronze._file_row_number as source_file_row_number,
        bronze._loaded_at as loaded_at

    from bronze

),

deduplicated as (

    -- One row per listing per scrape time; repeats (e.g. a reloaded file) hold the same data.
    -- Rows without an id are kept so the not_null test on listing_id reports them.
    select * from typed
    qualify
        listing_id is null
        or row_number() over (partition by listing_id, scraped_at_utc order by null) = 1

),

{{ listings_enrichment_ctes('deduplicated') }}

select * from final
