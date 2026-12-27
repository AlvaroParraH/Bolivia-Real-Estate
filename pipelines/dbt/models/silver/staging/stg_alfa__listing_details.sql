-- ALFA details from authorized public listing pages; agent and contact data are excluded.
-- Joins stg_alfa__listings on listing_id. Coordinates are limited to Bolivia.

with bronze as (

    select * from {{ source('bronze', 'raw_alfa_listing_details') }}

),

places as (

    select * from {{ ref('place_departments') }}

),

typed as (

    select
        nullif(trim(bronze.property_id), '') as listing_id,
        nullif(trim(bronze.url), '') as url,
        bronze.fetch_status,
        convert_timezone('UTC', bronze.insert_datetime)::timestamp_ntz as fetched_at_utc,
        bronze._batch_id as batch_id,
        nullif(trim(bronze.listing_code), '') as listing_code,
        -- schema.org offer availability; 'InStock' on every live page, so not a sold signal.
        nullif(trim(bronze.listing_status), '') as listing_status,
        nullif(trim(bronze.property_type), '') as property_type_raw,
        case
            when bronze.property_type = 'Departamento' then 'departamento'
            when bronze.property_type = 'Casa' then 'casa'
            when bronze.property_type = 'Terreno' then 'terreno'
            when bronze.property_type is not null then 'otro'
        end as property_type,
        nullif(trim(bronze.property_subtype), '') as property_subtype,
        {{ normalize_operation("split_part(bronze.operation, '/', 1)") }} as operation,
        case
            when upper(trim(bronze.currency)) = 'USD' then 'USD'
            when upper(trim(bronze.currency)) in ('BOB', 'BS', 'BS.') then 'BOB'
        end as price_currency,
        nullif(bronze.price_amount, 0) as price_amount,
        nullif(trim(bronze.price_text), '') as price_text,
        coalesce(
            {{ normalize_department('bronze.department') }},
            places.department
        ) as department,
        nullif(trim(bronze.city), '') as city,
        nullif(trim(bronze.zone), '') as zone_name,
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
        nullif(bronze.land_m2, 0) as land_m2,
        nullif(bronze.built_m2, 0) as built_m2,
        case when bronze.area_m2 > 0 and bronze.area_m2 < 999999 then bronze.area_m2 end as area_m2,
        bronze.bedrooms,
        bronze.bathrooms,
        bronze.half_bathrooms,
        bronze.parking_spaces,
        case when bronze.floor_number between 0 and 60 then bronze.floor_number end as floor_number,
        case
            when bronze.year_built between 1900 and year(bronze.insert_datetime) + 5 then bronze.year_built
        end as year_built,
        nullif(trim(bronze.condition), '') as "condition",
        nullif(trim(bronze.construction_quality), '') as construction_quality,
        try_to_date(left(bronze.listed_on, 10)) as listed_on,
        try_to_timestamp_ntz(bronze.updated_at) as updated_at_utc,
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

    -- Keep one row per listing: a successful fetch beats a 404, then the earliest fetch wins.
    select * from typed
    qualify
        listing_id is null
        or row_number() over (
            partition by listing_id
            order by fetch_status = 'ok' desc, fetched_at_utc asc, source_file asc, source_file_row_number asc
        ) = 1

),

final as (

    select
        deduplicated.*,
        coalesce(array_size(deduplicated.features) > 0, false) as has_amenity_list,
        -- Flags use the option names of ALFA's form; NULL when the listing has no amenity list.
        -- ALFA's form has no pool, furnished, gym, grill, terrace or pets option.
        {{ amenity_flag('deduplicated.features', 'ascensor') }} as has_elevator,
        {{ amenity_flag('deduplicated.features', 'balcon') }} as has_balcony,
        {{ amenity_flag('deduplicated.features', 'aire acondicionado') }} as has_air_conditioning,
        {{ amenity_flag('deduplicated.features', 'cocina equipada') }} as has_equipped_kitchen,
        {{ amenity_flag('deduplicated.features', 'patio') }} as has_patio,
        (
            {{ amenity_flag('deduplicated.features', 'vigilancia') }}
            or {{ amenity_flag('deduplicated.features', 'camaras cctv') }}
            or {{ amenity_flag('deduplicated.features', 'alarma de seguridad') }}
        ) as has_security,
        {{ amenity_flag('deduplicated.features', 'es esquina') }} as is_corner,
        {{ amenity_flag('deduplicated.features', 'acceso discapacitados') }} as has_wheelchair_access
    from deduplicated

)

select * from final
