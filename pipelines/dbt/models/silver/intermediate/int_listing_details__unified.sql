-- Listing details from all four agencies in one shape: one row per listing per agency.
-- Each agency publishes different fields; a column is NULL for agencies that do not publish it
-- (see the YAML for which agencies fill each one). Amenity flags are NULL when the listing has
-- no amenity list, so "no" is never confused with "not stated".
-- Prices are left out: they change between scrapes and live in int_listing_lifecycle.

with c21 as (

    select
        'c21' as source,
        listing_id,
        url,
        fetch_status,
        fetched_at_utc,
        batch_id,
        listing_status as agency_status,
        case
            when property_subtype in ('departamento', 'penthouse') then 'departamento'
            when property_subtype in ('casa', 'casa-en-condominio') then 'casa'
            when property_subtype = 'terreno' then 'terreno'
            when property_subtype is not null then 'otro'
        end as property_type,
        operation,
        department,
        municipality as city,
        null::varchar as zone_name,
        latitude,
        longitude,
        land_m2,
        built_m2,
        bedrooms,
        bathrooms,
        half_bathrooms,
        parking_spaces,
        floor_number,
        year_built,
        is_year_built_from_age,
        condition as property_condition,
        construction_quality,
        has_feature_checklist as has_amenity_list,
        has_elevator,
        has_private_pool as has_pool,
        is_furnished,
        has_equipped_kitchen,
        has_terrace,
        null::boolean as has_balcony,
        has_air_conditioning,
        null::boolean as has_security,
        has_barbecue,
        has_walk_in_closet,
        has_sauna,
        null::boolean as has_garden,
        photo_urls,
        photo_count
    from {{ ref('stg_c21__listing_details') }}

),

remax as (

    select
        'remax' as source,
        listing_id,
        url,
        fetch_status,
        fetched_at_utc,
        batch_id,
        listing_status as agency_status,
        property_type,
        operation,
        department,
        city,
        zone_name,
        latitude,
        longitude,
        null::float as land_m2,
        null::float as built_m2,
        bedrooms,
        bathrooms,
        null::number as half_bathrooms,
        null::number as parking_spaces,
        null::number as floor_number,
        null::number as year_built,
        false as is_year_built_from_age,
        null::varchar as property_condition,
        null::varchar as construction_quality,
        has_amenity_list,
        has_elevator,
        has_pool,
        is_furnished,
        null::boolean as has_equipped_kitchen,
        has_terrace,
        has_balcony,
        null::boolean as has_air_conditioning,
        null::boolean as has_security,
        null::boolean as has_barbecue,
        has_walk_in_closet,
        has_sauna,
        has_garden,
        photo_urls,
        photo_count
    from {{ ref('stg_remax__listing_details') }}

),

alfa as (

    select
        'alfa' as source,
        listing_id,
        url,
        fetch_status,
        fetched_at_utc,
        batch_id,
        -- ALFA's status is schema.org availability ('InStock' on every live page): not a deal signal.
        null::varchar as agency_status,
        property_type,
        operation,
        department,
        city,
        zone_name,
        latitude,
        longitude,
        -- ALFA detail pages never fill built or land area; land listings carry it as area_m2.
        -- ALFA built sizes come from the search cards (stg_alfa__listings).
        coalesce(land_m2, case when property_type = 'terreno' then area_m2 end) as land_m2,
        built_m2,
        bedrooms,
        bathrooms,
        half_bathrooms,
        parking_spaces,
        floor_number,
        year_built,
        false as is_year_built_from_age,
        "condition" as property_condition,
        construction_quality,
        has_amenity_list,
        has_elevator,
        null::boolean as has_pool,
        null::boolean as is_furnished,
        has_equipped_kitchen,
        null::boolean as has_terrace,
        has_balcony,
        has_air_conditioning,
        has_security,
        null::boolean as has_barbecue,
        null::boolean as has_walk_in_closet,
        null::boolean as has_sauna,
        null::boolean as has_garden,
        photo_urls,
        photo_count
    from {{ ref('stg_alfa__listing_details') }}

),

firmacasas as (

    select
        'firmacasas' as source,
        listing_id,
        url,
        fetch_status,
        fetched_at_utc,
        batch_id,
        null::varchar as agency_status,
        property_type,
        operation,
        department,
        city,
        zone_name,
        latitude,
        longitude,
        land_m2,
        built_m2,
        bedrooms,
        bathrooms,
        null::number as half_bathrooms,
        parking_spaces,
        null::number as floor_number,
        year_built,
        false as is_year_built_from_age,
        null::varchar as property_condition,
        null::varchar as construction_quality,
        has_amenity_list,
        has_elevator,
        has_pool,
        is_furnished,
        null::boolean as has_equipped_kitchen,
        null::boolean as has_terrace,
        null::boolean as has_balcony,
        null::boolean as has_air_conditioning,
        has_security,
        has_barbecue,
        null::boolean as has_walk_in_closet,
        null::boolean as has_sauna,
        null::boolean as has_garden,
        photo_urls,
        photo_count
    from {{ ref('stg_firmacasas__listing_details') }}

),

unioned as (

    select * from c21
    union all
    select * from remax
    union all
    select * from alfa
    union all
    select * from firmacasas

),

final as (

    select
        source || ':' || listing_id as listing_key,
        *
    from unioned
    where listing_id is not null

)

select * from final
