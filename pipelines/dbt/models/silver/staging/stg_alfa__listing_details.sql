-- ALFA details manually transcribed by a user; the program does not read listing pages.
-- Joins stg_alfa__listings on listing_id. Coordinates outside Bolivia are dropped.

with bronze as (

    select * from {{ source('bronze', 'raw_alfa_listing_details') }}

),

typed as (

    select
        nullif(trim(bronze.property_id), '') as listing_id,
        nullif(trim(bronze.url), '') as url,
        bronze.fetch_status,
        convert_timezone('UTC', bronze.insert_datetime)::timestamp_ntz as fetched_at_utc,
        bronze._batch_id as batch_id,
        nullif(trim(bronze.address), '') as address,
        case
            when
                bronze.latitude between -23 and -9.5
                and bronze.longitude between -70 and -57
                then bronze.latitude
        end as latitude,
        case
            when
                bronze.latitude between -23 and -9.5
                and bronze.longitude between -70 and -57
                then bronze.longitude
        end as longitude,
        bronze.listed_on,
        bronze._source_file as source_file,
        bronze._file_row_number as source_file_row_number,
        bronze._loaded_at as loaded_at
    from bronze

),

deduplicated as (

    -- A user-confirmed live listing beats a removed listing; keep the earliest successful capture.
    select * from typed
    qualify
        listing_id is null
        or row_number() over (
            partition by listing_id
            order by fetch_status = 'ok' desc, fetched_at_utc asc, source_file asc, source_file_row_number asc
        ) = 1

)

select * from deduplicated
