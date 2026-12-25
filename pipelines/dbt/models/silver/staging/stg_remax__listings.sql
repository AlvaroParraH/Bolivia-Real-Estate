-- RE/MAX listings, cleaned: one row per listing per scrape time (INSERT_DATETIME).
-- Same column layout as the other stg_<source>__listings models.
-- CITY is a municipality slug (e.g. 'cotoca'), mapped to its department by the place_departments seed.

with bronze as (

    select * from {{ source('bronze', 'raw_remax_listings') }}

),

places as (

    select * from {{ ref('place_departments') }}

),

typed as (

    select
        'remax' as source,
        nullif(trim(bronze.property_id), '') as listing_id,
        bronze._batch_id as batch_id,
        convert_timezone('UTC', bronze.insert_datetime)::timestamp_ntz as scraped_at_utc,

        places.department,
        nullif(trim(bronze.location), '') as location_text,

        nullif(trim(bronze.property_type), '') as property_type_raw,
        case
            when
                bronze.property_type in (
                    'Departamento', 'Condominio / Departamento', 'Penthouse', 'Dúplex',
                    'Estudio/Monoambiente'
                )
                then 'departamento'
            when
                bronze.property_type in ('Casa', 'Casa de Calidad', 'Casa de Campo', 'Quinta')
                then 'casa'
            when bronze.property_type in ('Terreno', 'Terreno Comercial') then 'terreno'
            when bronze.property_type is not null then 'otro'
        end as property_type,
        {{ normalize_operation('bronze.transaction_type') }} as operation,

        nullif(trim(bronze.price_text), '') as price_text,
        bronze.price_amount::float as price_amount,
        -- RE/MAX shows every price as 'USD <amount>'.
        case
            when bronze.price_amount is null then null
            when bronze.price_text ilike '%usd%' or contains(bronze.price_text, '$') then 'USD'
            when regexp_like(bronze.price_text, '.*(^|[^a-z])(bs|bob)([^a-z]|$).*', 'i') then 'BOB'
        end as price_currency,

        nullif(bronze.land_m2, 0)::float as land_m2,
        nullif(bronze.construction_m2, 0)::float as built_m2,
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
