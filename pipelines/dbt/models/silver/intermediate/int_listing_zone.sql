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
{% set max_listings_at_same_point = 10 %}  {# more than this is a default pin: no vote #}
{% set min_votes = 3 %}
{% set min_vote_share = 0.5 %}
{# Labels too broad to name a zone (city areas, compass points). Department names, and the name
   of the listing's own municipality or city, are excluded too. Other municipality names are kept:
   some are also zone names elsewhere ('Calacoto' is a La Paz zone and a rural municipality). #}
{% set broad_zone_keys = ['sur', 'norte', 'centro', 'central', 'este', 'oeste', 'ciudad', 'otro',
   'otros', 'la paz', 'santa cruz', 'zona sur', 'zona norte', 'zona central'] %}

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

located as (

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

),

broad_zone_keys as (

    {% for key in broad_zone_keys %}
        select '{{ key }}' as zone_key
        union distinct
    {% endfor %}
    select {{ zone_key('department') }} from {{ ref('osm_municipalities') }}

),

agency_labels as (

    -- The agency's zone name as a vote for the listing's OSM zone: only real labels (not a
    -- city or compass area) on a real pin (not a default point shared by many listings).
    select
        located.listing_key,
        located.osm_zone_id,
        {{ zone_key('located.agency_zone_name') }} as zone_key,
        {{ zone_display_name('located.agency_zone_name') }} as zone_label,
        located.osm_zone_id is not null
        and located.listings_at_same_point <= {{ max_listings_at_same_point }} as is_vote
    from located
    where
        located.agency_zone_name is not null
        and {{ zone_key('located.agency_zone_name') }} not in (
            select broad_zone_keys.zone_key from broad_zone_keys
        )
        and {{ zone_key('located.agency_zone_name') }} != ''
        and {{ zone_key('located.agency_zone_name') }} not in (
            coalesce({{ zone_key('located.osm_municipality') }}, ''),
            coalesce({{ zone_key('located.city') }}, '')
        )

),

display_names as (

    -- The spelling agents use most for each zone key, e.g. 'Achumani'.
    select
        zone_key,
        mode(zone_label) as zone_label
    from agency_labels
    group by zone_key

),

votes as (

    select
        osm_zone_id,
        zone_key,
        count(*) as votes,
        sum(count(*)) over (partition by osm_zone_id) as zone_votes
    from agency_labels
    where is_vote
    group by osm_zone_id, zone_key

),

zone_market_names as (

    -- The label most agents use for listings in each OSM zone, and whether it won clearly.
    select
        votes.osm_zone_id,
        display_names.zone_label as agent_zone_name,
        votes.zone_votes as agent_zone_votes,
        round(votes.votes / votes.zone_votes, 2) as agent_zone_vote_share,
        votes.zone_votes >= {{ min_votes }}
        and votes.votes / votes.zone_votes >= {{ min_vote_share }} as is_agent_zone_name_accepted
    from votes
    inner join display_names
        on votes.zone_key = display_names.zone_key
    qualify
        row_number() over (
            partition by votes.osm_zone_id order by votes.votes desc, votes.zone_key asc
        ) = 1

),

overrides as (

    select
        osm_zone_id,
        market_zone_name
    from {{ ref('zone_name_overrides') }}

),

final as (

    select
        located.*,
        zone_market_names.agent_zone_name as osm_zone_agent_name,
        zone_market_names.agent_zone_votes as osm_zone_agent_votes,
        zone_market_names.agent_zone_vote_share as osm_zone_agent_vote_share,
        coalesce(zone_market_names.is_agent_zone_name_accepted, false) as is_osm_zone_agent_name_accepted,
        -- The zone name buyers and agents use: the agency's own label, else a manual override for
        -- the OSM zone, else the label agents use around that OSM zone, else the OSM name, else a
        -- broad agency label ('Sur') as a last resort.
        coalesce(
            own_display.zone_label,
            overrides.market_zone_name,
            iff(zone_market_names.is_agent_zone_name_accepted, zone_market_names.agent_zone_name, null),
            located.osm_zone_name,
            {{ zone_display_name('located.agency_zone_name') }}
        ) as market_zone_name,
        case
            when own_display.zone_label is not null then 'agency'
            when overrides.market_zone_name is not null then 'override'
            when zone_market_names.is_agent_zone_name_accepted then 'agent_vote'
            when located.osm_zone_name is not null then 'osm'
            when located.agency_zone_name is not null then 'agency_broad'
        end as market_zone_source
    from located
    left join agency_labels as own_label
        on located.listing_key = own_label.listing_key
    left join display_names as own_display
        on own_label.zone_key = own_display.zone_key
    left join overrides
        on located.osm_zone_id = overrides.osm_zone_id
    left join zone_market_names
        on located.osm_zone_id = zone_market_names.osm_zone_id

)

select * from final
