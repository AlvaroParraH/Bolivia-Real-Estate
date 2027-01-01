-- One row per likely home: listings of the same home at several agencies, or published again by the
-- same agency, count once. Details come from its most recently seen listing.

with members as (

    select
        listings.*,
        property_links.match_type,
        property_links.match_confidence,
        property_links.is_matchable,
        listing_facts.first_seen_date,
        listing_facts.last_seen_date,
        listing_facts.is_in_latest_batch,
        listing_facts.last_price_usd,
        listing_facts.price_usd_per_m2
    from {{ ref('dim_listing') }} as listings
    inner join {{ ref('int_listing_property') }} as property_links
        on listings.listing_key = property_links.listing_key
    inner join {{ ref('fct_listing_lifecycle') }} as listing_facts
        on listings.listing_key = listing_facts.listing_key

),

totals as (

    select
        property_key,
        count(*) as listings,
        count(distinct source) as agencies,
        listagg(distinct source, ', ') within group (order by source) as agency_list,
        listagg(distinct match_type, '+') within group (order by match_type) as match_type,
        case
            when count(*) > 1 then iff(boolor_agg(match_confidence = 'medium'), 'medium', 'high')
        end as match_confidence,
        min(first_seen_date) as first_seen_date,
        max(last_seen_date) as last_seen_date,
        boolor_agg(is_in_latest_batch) as is_listed_now,
        min(iff(is_in_latest_batch, last_price_usd, null)) as lowest_price_now_usd,
        max(iff(is_in_latest_batch, last_price_usd, null)) as highest_price_now_usd
    from members
    group by property_key

),

latest as (

    select *
    from members
    qualify
        row_number() over (
            partition by property_key order by last_seen_date desc, first_seen_date desc, listing_key asc
        ) = 1

),

final as (

    select
        totals.property_key,
        latest.listing_key as main_listing_key,
        latest.zone_key,
        totals.listings,
        totals.agencies,
        totals.agency_list,
        totals.match_type,
        totals.match_confidence,
        latest.is_matchable,
        latest.is_in_development,
        latest.similar_units_nearby,
        latest.property_type,
        latest.operation,
        latest.built_m2,
        latest.land_m2,
        latest.bedrooms,
        latest.bathrooms,
        latest.last_price_usd,
        latest.price_usd_per_m2,
        totals.lowest_price_now_usd,
        totals.highest_price_now_usd,
        totals.first_seen_date,
        totals.last_seen_date,
        totals.is_listed_now,
        latest.latitude,
        latest.longitude,
        latest.url
    from totals
    inner join latest
        on totals.property_key = latest.property_key

)

select * from final
