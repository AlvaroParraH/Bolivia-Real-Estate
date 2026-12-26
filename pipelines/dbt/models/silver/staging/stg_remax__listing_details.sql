-- RE/MAX listing details, cleaned: one row per listing (details are fetched once per listing).
-- Joins stg_remax__listings on listing_id (the listing slug). Raw Bronze columns are prefixed with "bronze.".
-- CITY (e.g. 'Santa Cruz de la Sierra') maps to its department through the place_departments seed.

with bronze as (

    select * from {{ source('bronze', 'raw_remax_listing_details') }}

),

places as (

    select * from {{ ref('place_departments') }}

),

typed as (

    select
        nullif(trim(bronze.property_id), '') as listing_id,
        bronze.listing_id as remax_id,
        nullif(trim(bronze.mls_id), '') as mls_id,
        nullif(trim(bronze.url), '') as url,
        bronze.fetch_status,
        convert_timezone('UTC', bronze.insert_datetime)::timestamp_ntz as fetched_at_utc,
        bronze._batch_id as batch_id,

        nullif(trim(bronze.listing_status), '') as listing_status,
        bronze.is_published = 1 as is_published,
        {{ normalize_operation('bronze.operation') }} as operation,
        nullif(trim(bronze.contract_type), '') as contract_type,
        nullif(trim(bronze.property_subtype), '') as property_type_raw,
        case
            when
                bronze.property_subtype in (
                    'Departamento', 'Condominio / Departamento', 'Penthouse', 'Dúplex',
                    'Estudio/Monoambiente'
                )
                then 'departamento'
            when
                bronze.property_subtype in ('Casa', 'Casa de Calidad', 'Casa de Campo', 'Quinta')
                then 'casa'
            when bronze.property_subtype in ('Terreno', 'Terreno Comercial') then 'terreno'
            when bronze.property_subtype is not null then 'otro'
        end as property_type,
        nullif(trim(bronze.area_type), '') as area_type,

        places.department,
        nullif(trim(bronze.city), '') as city,
        nullif(trim(bronze.province), '') as province,
        nullif(trim(bronze.zone), '') as zone_name,
        -- Coordinates outside Bolivia are agent typos or test listings.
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

        bronze.bedrooms,
        bronze.bathrooms,
        nullif(bronze.price_usd, 0) as price_usd,
        nullif(bronze.price_bob, 0) as price_bob,
        bronze.exchange_rate,
        bronze.is_price_hidden = 1 as is_price_hidden,
        bronze.quality_score,
        try_to_date(left(bronze.listed_on, 10)) as listed_on,
        try_to_date(left(bronze.first_upload_on, 10)) as first_upload_on,
        try_to_date(left(bronze.contract_end_on, 10)) as contract_end_on,
        try_to_date(left(bronze.cancelled_on, 10)) as cancelled_on,
        convert_timezone('UTC', try_to_timestamp_tz(bronze.created_at))::timestamp_ntz as created_at_utc,
        convert_timezone('UTC', try_to_timestamp_tz(bronze.updated_at))::timestamp_ntz as updated_at_utc,

        try_parse_json(bronze.features_json) as features,
        try_parse_json(bronze.photo_urls) as photo_urls,
        bronze.photo_count,

        bronze._source_file as source_file,
        bronze._file_row_number as source_file_row_number,
        bronze._loaded_at as loaded_at

    from bronze
    left join places
        on {{ normalize_place_key('bronze.city') }} = places.place_key

),

deduplicated as (

    -- One row per listing: a successful fetch beats a 404, then the earliest fetch wins.
    -- Rows without an id are kept so the not_null test on listing_id reports them.
    select * from typed
    qualify
        listing_id is null
        or row_number() over (
            partition by listing_id
            order by
                fetch_status = 'ok' desc, fetched_at_utc asc, source_file asc, source_file_row_number asc
        ) = 1

),

final as (

    select
        deduplicated.*,
        coalesce(array_size(deduplicated.features) > 0, false) as has_amenity_list,
        -- Amenities: NULL when the agent ticked none (not stated), else TRUE or FALSE.
        {{ amenity_flag('deduplicated.features', 'piscina') }} as has_pool,
        {{ amenity_flag('deduplicated.features', 'parqueo') }} as has_parking,
        {{ amenity_flag('deduplicated.features', 'parqueo subterraneo') }} as has_underground_parking,
        {{ amenity_flag('deduplicated.features', 'ascensor') }} as has_elevator,
        {{ amenity_flag('deduplicated.features', 'amoblado') }} as is_furnished,
        {{ amenity_flag('deduplicated.features', 'jardin') }} as has_garden,
        {{ amenity_flag('deduplicated.features', 'terraza') }} as has_terrace,
        {{ amenity_flag('deduplicated.features', 'balcon') }} as has_balcony,
        {{ amenity_flag('deduplicated.features', 'vestidor') }} as has_walk_in_closet,
        {{ amenity_flag('deduplicated.features', 'lavanderia') }} as has_laundry,
        {{ amenity_flag('deduplicated.features', 'sauna') }} as has_sauna,
        {{ amenity_flag('deduplicated.features', 'conserje') }} as has_concierge,
        {{ amenity_flag('deduplicated.features', 'a estrenar') }} as is_brand_new
    from deduplicated

)

select * from final
