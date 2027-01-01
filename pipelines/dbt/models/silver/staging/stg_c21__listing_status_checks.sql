-- Every time a Century 21 listing page was read, with the status it showed: one row per listing per
-- check. The first check comes with the details; later ones from run_c21_details.py --recheck-gone.

with checks as (

    select
        nullif(trim(bronze.property_id), '') as listing_id,
        convert_timezone('UTC', bronze.insert_datetime)::timestamp_ntz as checked_at_utc,
        bronze.fetch_status,
        bronze.listing_status,
        bronze._batch_id as batch_id,
        bronze._source_file as source_file,
        bronze._file_row_number as source_file_row_number
    from {{ source('bronze', 'raw_c21_listing_details') }} as bronze

),

deduplicated as (

    -- A file loaded twice repeats its checks.
    select * from checks
    where listing_id is not null
    qualify
        row_number() over (
            partition by listing_id, checked_at_utc order by source_file asc, source_file_row_number asc
        ) = 1

),

final as (

    select
        listing_id || ':' || to_varchar(checked_at_utc, 'YYYYMMDDHH24MISSFF6') as status_check_key,
        listing_id,
        checked_at_utc,
        fetch_status,
        listing_status,
        row_number() over (partition by listing_id order by checked_at_utc) as check_number,
        -- The check that tells most: the newest one that found the page, else the newest 404.
        row_number() over (
            partition by listing_id order by fetch_status = 'ok' desc, checked_at_utc desc
        ) = 1 as is_current_status,
        batch_id
    from deduplicated

)

select * from final
