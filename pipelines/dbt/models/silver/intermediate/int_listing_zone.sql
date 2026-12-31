-- Zone of every listing, from its coordinates and OpenStreetMap: one row per listing, kept even
-- when there are no coordinates or no mapped zone nearby (those columns are then NULL).
-- Zones are mostly mapped as a single centre point, so a listing gets the nearest zone centre
-- within max_zone_distance_m; municipalities and districts are outlines, so a listing gets the
-- ones it lies in.
-- The agency's own zone name is kept alongside for comparison.

{{ config(materialized='table') }}

{% set max_zone_distance_m = 2000 %}
{% set h3_resolution = 7 %}  {# hexagons about 1.2 km across #}
{% set h3_rings = 2 %}  {# zone cells plus two rings cover at least max_zone_distance_m #}

with listings as (

    select
        all_listings.listing_key,
        all_listings.source,
        all_listings.department,
        details.city,
        details.zone_name as agency_zone_name,
        details.latitude,
        details.longitude,
        case
            when details.latitude is not null and details.longitude is not null
                then st_makepoint(details.longitude, details.latitude)
        end as geo_point
    from {{ ref('int_listing_lifecycle') }} as all_listings
    left join {{ ref('int_listing_details__unified') }} as details
        on all_listings.listing_key = details.listing_key

),

zones as (

    select
        osm_id,
        zone_name,
        place_type,
        st_makepoint(longitude, latitude) as geo_point
    from {{ ref('osm_zones') }}

),

zone_cells as (

    -- Every H3 cell within reach of each zone centre, so the distance check below only compares a
    -- listing with nearby zones.
    select
        zones.osm_id,
        zones.zone_name,
        zones.place_type,
        zones.geo_point,
        cells.value::number as h3_cell
    from zones,
        lateral flatten(
            input => h3_grid_disk(h3_point_to_cell(zones.geo_point, {{ h3_resolution }}), {{ h3_rings }})
        ) as cells

),

nearest_zone as (

    select
        listings.listing_key,
        zone_cells.osm_id as osm_zone_id,
        zone_cells.zone_name as osm_zone_name,
        zone_cells.place_type as osm_zone_place_type,
        round(st_distance(listings.geo_point, zone_cells.geo_point)) as osm_zone_distance_m
    from listings
    inner join zone_cells
        on h3_point_to_cell(listings.geo_point, {{ h3_resolution }}) = zone_cells.h3_cell
    where st_distance(listings.geo_point, zone_cells.geo_point) <= {{ max_zone_distance_m }}
    qualify
        row_number() over (
            partition by listings.listing_key
            order by st_distance(listings.geo_point, zone_cells.geo_point), zone_cells.osm_id
        ) = 1

),

districts as (

    select
        osm_id,
        district_name,
        admin_level,
        try_to_geography(outline_wkt, true) as outline
    from {{ ref('osm_districts') }}

),

containing_district as (

    -- The smallest outline at each admin level that contains the listing.
    select
        listings.listing_key,
        districts.admin_level,
        districts.district_name
    from listings
    inner join districts
        on st_contains(districts.outline, listings.geo_point)
    qualify
        row_number() over (
            partition by listings.listing_key, districts.admin_level
            order by st_area(districts.outline), districts.osm_id
        ) = 1

),

municipalities as (

    select
        osm_id,
        municipality_name,
        department,
        try_to_geography(outline_wkt, true) as outline
    from {{ ref('osm_municipalities') }}

),

containing_municipality as (

    -- Simplified outlines can overlap slightly at borders: keep the smallest one.
    select
        listings.listing_key,
        municipalities.municipality_name,
        municipalities.department
    from listings
    inner join municipalities
        on st_contains(municipalities.outline, listings.geo_point)
    qualify
        row_number() over (
            partition by listings.listing_key
            order by st_area(municipalities.outline), municipalities.osm_id
        ) = 1

),

final as (

    select
        listings.listing_key,
        listings.source,
        listings.department,
        listings.city,
        listings.latitude,
        listings.longitude,
        listings.geo_point is not null as has_coordinates,
        -- Agents often drop many listings on one default pin (a city centre, a project): a high
        -- count means the coordinates, and so the OSM zone and district, describe that pin.
        case
            when listings.geo_point is not null
                then count(*) over (partition by round(listings.latitude, 4), round(listings.longitude, 4))
        end as listings_at_same_point,
        listings.agency_zone_name,
        nearest_zone.osm_zone_id,
        nearest_zone.osm_zone_name,
        nearest_zone.osm_zone_place_type,
        nearest_zone.osm_zone_distance_m,
        municipality.municipality_name as osm_municipality,
        municipality.department as osm_department,
        district.district_name as osm_district_name,
        subdistrict.district_name as osm_subdistrict_name,
        -- One zone per listing: the mapped zone where there is one nearby, else the agency's.
        coalesce(nearest_zone.osm_zone_name, listings.agency_zone_name) as zone_name,
        case
            when nearest_zone.osm_zone_name is not null then 'osm'
            when listings.agency_zone_name is not null then 'agency'
        end as zone_name_source,
        -- FALSE flags listings whose pin is in another department than the agency filed them under.
        case
            when listings.department is not null and municipality.department is not null
                then listings.department = municipality.department
        end as is_department_match,
        -- Same zone when one normalized name contains the other ('Zona Sopocachi' ~ 'Sopocachi').
        case
            when listings.agency_zone_name is not null and nearest_zone.osm_zone_name is not null
                then
                    contains(
                        {{ normalize_place_key('listings.agency_zone_name') }},
                        {{ normalize_place_key('nearest_zone.osm_zone_name') }}
                    )
                    or contains(
                        {{ normalize_place_key('nearest_zone.osm_zone_name') }},
                        {{ normalize_place_key('listings.agency_zone_name') }}
                    )
        end as is_agency_zone_match
    from listings
    left join containing_municipality as municipality
        on listings.listing_key = municipality.listing_key
    left join nearest_zone
        on listings.listing_key = nearest_zone.listing_key
    left join containing_district as district
        on listings.listing_key = district.listing_key and district.admin_level = 9
    left join containing_district as subdistrict
        on listings.listing_key = subdistrict.listing_key and subdistrict.admin_level = 10

)

select * from final
