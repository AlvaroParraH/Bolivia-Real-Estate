-- Century 21 listing details, cleaned: one row per listing (details are fetched once per listing).
-- Joins stg_c21__listings on listing_id. Raw Bronze columns are prefixed with "bronze.".

with bronze as (

    select * from {{ source('bronze', 'raw_c21_listing_details') }}

),

typed as (

    select
        nullif(trim(bronze.property_id), '') as listing_id,
        nullif(trim(bronze.url), '') as url,
        bronze.fetch_status,
        convert_timezone('UTC', bronze.insert_datetime)::timestamp_ntz as fetched_at_utc,
        bronze._batch_id as batch_id,

        bronze.listing_status,
        bronze.is_published = 1 as is_published,
        lower(bronze.property_category) as property_category,
        lower(bronze.property_subtype) as property_subtype,
        {{ normalize_operation('bronze.operation') }} as operation,

        {{ normalize_department('bronze.department') }} as department,
        bronze.municipality,
        bronze.street,
        bronze.street_number,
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

        nullif(bronze.land_m2, 0) as land_m2,
        nullif(bronze.built_m2, 0) as built_m2,
        nullif(bronze.garden_m2, 0) as garden_m2,
        nullif(bronze.front_m, 0) as front_m,
        nullif(bronze.depth_m, 0) as depth_m,
        bronze.bedrooms,
        bronze.bathrooms,
        bronze.half_bathrooms,
        bronze.rooms,
        bronze.parking_spaces,
        bronze.floors_built,
        bronze.floor_number,
        bronze.elevators,
        -- Some agents type the building's age instead of the year. Ages 1-99 become the fetch
        -- year minus the age; 0 means new only when the listing says so (else it is a blank).
        case
            when bronze.year_built between 1900 and year(bronze.insert_datetime) + 5 then bronze.year_built
            when bronze.year_built between 1 and 99 then year(bronze.insert_datetime) - bronze.year_built
            when bronze.year_built = 0 and bronze.condition = 'Nuevo' then year(bronze.insert_datetime)
        end as year_built,
        coalesce(
            bronze.year_built between 0 and 99
            and (bronze.year_built > 0 or bronze.condition = 'Nuevo'),
            false
        ) as is_year_built_from_age,

        bronze.construction_quality,
        bronze.condition,
        bronze.floor_type,
        bronze.kitchen,
        bronze.building_class,
        bronze.land_shape,
        bronze.land_use,
        bronze.maintenance_fee,

        bronze.days_on_site,
        bronze.days_since_modified,
        try_to_timestamp_ntz(bronze.modified_at) as modified_at_utc,
        try_to_date(left(bronze.last_remodel_at, 10)) as last_remodel_on,

        -- An empty checklist ({}) means the agent filled nothing in: treat it as no checklist.
        case
            when array_size(object_keys(try_parse_json(bronze.features_json))) > 0
                then try_parse_json(bronze.features_json)
        end as features,
        try_parse_json(bronze.photo_urls) as photo_urls,
        bronze.photo_count,

        bronze._source_file as source_file,
        bronze._file_row_number as source_file_row_number,
        bronze._loaded_at as loaded_at

    from bronze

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
        -- C21's own status when the details were fetched (a one-time snapshot).
        deduplicated.listing_status = 'cerrada' as is_closed,
        deduplicated.listing_status in ('conContratoFirmado', 'conIntencion') as is_under_offer,
        deduplicated.features is not null as has_feature_checklist,
        -- Amenities: NULL when the listing has no checklist (not filled in), false when the box is unticked.
        {{ checklist_flag('deduplicated.features', 'albercaPrivada') }} as has_private_pool,
        {{ checklist_flag('deduplicated.features', 'jacuzzi') }} as has_jacuzzi,
        {{ checklist_flag('deduplicated.features', 'sauna') }} as has_sauna,
        {{ checklist_flag('deduplicated.features', 'elevador') }} as has_elevator,
        {{ checklist_flag('deduplicated.features', 'amueblado') }} as is_furnished,
        {{ checklist_flag('deduplicated.features', 'cocinaEquipada') }} as has_equipped_kitchen,
        {{ checklist_flag('deduplicated.features', 'terraza') }} as has_terrace,
        {{ checklist_flag('deduplicated.features', 'aireAcondicionado') }} as has_air_conditioning,
        {{ checklist_flag('deduplicated.features', 'estacionamientoBajoTecho') }} as has_covered_parking,
        {{ checklist_flag('deduplicated.features', 'estacionamientoVisitas') }} as has_visitor_parking,
        {{ checklist_flag('deduplicated.features', 'areaJuegosInfantiles') }} as has_play_area,
        {{ checklist_flag('deduplicated.features', 'casaClub') }} as has_clubhouse,
        {{ checklist_flag('deduplicated.features', 'areaSocial') }} as has_social_area,
        {{ checklist_flag('deduplicated.features', 'hornoBarbacoa') }} as has_barbecue,
        {{ checklist_flag('deduplicated.features', 'vestidor') }} as has_walk_in_closet,
        {{ checklist_flag('deduplicated.features', 'areaServicio') }} as has_service_area
    from deduplicated

)

select * from final
