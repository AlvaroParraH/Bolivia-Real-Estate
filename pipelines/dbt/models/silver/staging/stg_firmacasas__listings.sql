-- Firmacasas listings, cleaned: one row per listing per scrape time (INSERT_DATETIME).
-- Same column layout as the other stg_<source>__listings models.
-- CITY is a city name (e.g. 'El Alto'), mapped to its department by the place_departments seed.
-- AGENT_NAME and AGENT_PHONE are personal data and are deliberately not selected.

with bronze as (

    select * from {{ source('bronze', 'raw_firmacasas_listings') }}

),

places as (

    select * from {{ ref('place_departments') }}

),

typed as (

    select
        'firmacasas' as source,
        nullif(trim(bronze.property_id), '') as listing_id,
        bronze._batch_id as batch_id,
        convert_timezone('UTC', bronze.insert_datetime)::timestamp_ntz as scraped_at_utc,

        places.department,
        nullif(trim(bronze.location), '') as location_text,

        nullif(trim(bronze.property_category), '') as property_type_raw,
        case
            when bronze.property_category = 'Departamento' then 'departamento'
            when bronze.property_category in ('Casa', 'Quinta') then 'casa'
            when bronze.property_category = 'Terreno' then 'terreno'
            when bronze.property_category is not null then 'otro'
        end as property_type,
        {{ normalize_operation('bronze.transaction_type') }} as operation,

        nullif(trim(bronze.price_text), '') as price_text,
        bronze.price_amount,
        case
            when bronze.price_amount is null then null
            when upper(trim(bronze.currency)) = 'USD' then 'USD'
            when upper(trim(bronze.currency)) in ('BOB', 'BS', 'BS.') then 'BOB'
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
    left join places
        on {{ normalize_place_key('bronze.city') }} = places.place_key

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
