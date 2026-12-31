-- Review list: one row per OpenStreetMap zone that has listings, with the label agents use for it
-- and how clear the vote was. Use it to spot wrong names and add rows to the zone_name_overrides
-- seed.

with zone_listings as (

    select
        osm_zone_id,
        any_value(osm_zone_name) as osm_zone_name,
        any_value(osm_zone_place_type) as osm_zone_place_type,
        any_value(osm_zone_agent_name) as agent_zone_name,
        any_value(osm_zone_agent_votes) as agent_zone_votes,
        any_value(osm_zone_agent_vote_share) as agent_zone_vote_share,
        boolor_agg(is_osm_zone_agent_name_accepted) as is_agent_zone_name_accepted,
        count(*) as listings
    from {{ ref('int_listing_zone') }}
    where osm_zone_id is not null
    group by osm_zone_id

),

final as (

    select
        zone_listings.osm_zone_id,
        zone_listings.osm_zone_name,
        zone_listings.osm_zone_place_type,
        zones.municipality,
        zones.department,
        zone_listings.listings,
        zone_listings.agent_zone_name,
        zone_listings.agent_zone_votes,
        zone_listings.agent_zone_vote_share,
        zone_listings.is_agent_zone_name_accepted,
        overrides.market_zone_name as override_name,
        coalesce(
            overrides.market_zone_name,
            iff(zone_listings.is_agent_zone_name_accepted, zone_listings.agent_zone_name, null),
            zone_listings.osm_zone_name
        ) as market_zone_name
    from zone_listings
    left join {{ ref('osm_zones') }} as zones
        on zone_listings.osm_zone_id = zones.osm_id
    left join {{ ref('zone_name_overrides') }} as overrides
        on zone_listings.osm_zone_id = overrides.osm_zone_id

)

select * from final
