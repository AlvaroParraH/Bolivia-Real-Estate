-- One row per listing per agency with what describes the home: type, sizes, rooms, amenities and
-- location. Sizes and rooms come from the search results, or the listing page when missing there.

with final as (

    select
        listings.listing_key,
        listings.source,
        listings.listing_id,
        {{ zone_dimension_key(
            'coalesce(zones.osm_department, zones.department)',
            'zones.osm_municipality',
            'zones.market_zone_name'
        ) }} as zone_key,
        property_links.property_key,
        listings.property_type,
        listings.operation,
        coalesce(listings.built_m2, details.built_m2) as built_m2,
        coalesce(listings.land_m2, details.land_m2) as land_m2,
        coalesce(listings.bedrooms, details.bedrooms) as bedrooms,
        coalesce(listings.bathrooms, details.bathrooms) as bathrooms,
        details.parking_spaces,
        details.floor_number,
        details.year_built,
        details.is_year_built_from_age,
        details.property_condition,
        details.has_elevator,
        details.has_pool,
        details.is_furnished,
        details.has_equipped_kitchen,
        details.has_terrace,
        details.has_balcony,
        details.has_security,
        details.photo_count,
        property_links.is_in_development,
        property_links.similar_units_nearby,
        zones.latitude,
        zones.longitude,
        zones.market_zone_source,
        zones.osm_district_name,
        zones.osm_zone_distance_m,
        zones.listings_at_same_point,
        zones.has_coordinates
        and zones.listings_at_same_point <= {{ var('max_listings_at_same_point') }}
        and coalesce(zones.is_department_match, true) as is_location_reliable,
        listings.url
    from {{ ref('int_listing_lifecycle') }} as listings
    inner join {{ ref('int_listing_zone') }} as zones
        on listings.listing_key = zones.listing_key
    inner join {{ ref('int_listing_property') }} as property_links
        on listings.listing_key = property_links.listing_key
    left join {{ ref('int_listing_details__unified') }} as details
        on listings.listing_key = details.listing_key

)

select * from final
