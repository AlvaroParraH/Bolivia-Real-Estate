-- Firmacasas listing details, cleaned: one row per listing (details are fetched once per listing).
-- Joins stg_firmacasas__listings on listing_id. Raw Bronze columns are prefixed with "bronze.".
-- CITY is a city name (e.g. 'El Alto'), mapped to its department by the place_departments seed.

with bronze as (

    select * from {{ source('bronze', 'raw_firmacasas_listing_details') }}

),

places as (

    select * from {{ ref('place_departments') }}

),

typed as (

    select
        nullif(trim(bronze.property_id), '') as listing_id,
        bronze.listing_id as firmacasas_id,
        nullif(trim(bronze.url), '') as url,
        bronze.fetch_status,
        convert_timezone('UTC', bronze.insert_datetime)::timestamp_ntz as fetched_at_utc,
        bronze._batch_id as batch_id,

        bronze.property_category as property_type_raw,
        case
            when bronze.property_category = 'Departamento' then 'departamento'
            when bronze.property_category in ('Casa', 'Quinta') then 'casa'
            when bronze.property_category = 'Terreno' then 'terreno'
            when bronze.property_category is not null then 'otro'
        end as property_type,
        {{ normalize_operation('bronze.operation') }} as operation,
        bronze.property_state as property_state_code,

        case
            when upper(trim(bronze.currency)) = 'USD' then 'USD'
            when upper(trim(bronze.currency)) in ('BS', 'BS.') then 'BOB'
        end as price_currency,
        nullif(bronze.price, 0) as price_amount,
        bronze.has_offer = 1 as has_offer,
        nullif(bronze.offer_price, 0) as offer_price,

        places.department,
        nullif(trim(bronze.city), '') as city,
        nullif(trim(bronze.zone), '') as zone_name,
        nullif(trim(bronze.address), '') as address,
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

        nullif(bronze.total_area_m2, 0) as land_m2,
        nullif(bronze.built_m2, 0) as built_m2,
        case
            when bronze.year_built between 1900 and year(bronze.insert_datetime) + 5 then bronze.year_built
        end as year_built,
        bronze.bedrooms,
        bronze.bedrooms_suite,
        bronze.bathrooms,
        bronze.parking_spaces,
        bronze.is_pre_sale = 1 as is_pre_sale,
        bronze.is_exclusive = 1 as is_exclusive,
        nullif(trim(bronze.project_name), '') as project_name,
        try_to_date(left(bronze.project_start_date, 10)) as project_start_on,
        try_to_date(left(bronze.project_delivery_date, 10)) as project_delivery_on,
        try_to_date(left(bronze.contract_end_date, 10)) as contract_end_on,
        convert_timezone('UTC', try_to_timestamp_tz(bronze.created_at))::timestamp_ntz as created_at_utc,
        convert_timezone('UTC', try_to_timestamp_tz(bronze.approved_at))::timestamp_ntz as approved_at_utc,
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
        {{ amenity_flag('deduplicated.features', 'ascensor') }} as has_elevator,
        {{ amenity_flag('deduplicated.features', 'amoblado') }} as is_furnished,
        {{ amenity_flag('deduplicated.features', 'seguridad') }} as has_security,
        {{ amenity_flag('deduplicated.features', 'gimnasio') }} as has_gym,
        {{ amenity_flag('deduplicated.features', 'parrillero') }} as has_grill,
        {{ amenity_flag('deduplicated.features', 'churrasquera') }} as has_barbecue,
        {{ amenity_flag('deduplicated.features', 'areas verdes') }} as has_green_areas,
        {{ amenity_flag('deduplicated.features', 'condominio') }} as is_in_condominium,
        {{ amenity_flag('deduplicated.features', 'aceptan mascotas') }} as allows_pets
    from deduplicated

)

select * from final
