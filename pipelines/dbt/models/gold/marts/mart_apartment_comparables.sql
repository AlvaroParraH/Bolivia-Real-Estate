-- Apartments for sale right now that are fit to compare a home with: a usable price per m2, next to
-- the median of their zone and municipality. The home being priced is not in here: compare it at
-- query time (distance, size), so its location never reaches this repository.

with apartments as (

    select
        listings.listing_key,
        listings.source,
        zones.department,
        zones.municipality,
        zones.zone_name,
        listing_facts.zone_key,
        listing_facts.lifecycle_status,
        listing_facts.last_price_usd as price_usd,
        listing_facts.price_usd_per_m2,
        listings.built_m2,
        listings.bedrooms,
        listings.bathrooms,
        listings.parking_spaces,
        listings.floor_number,
        listings.year_built,
        listings.property_condition,
        listings.has_elevator,
        listings.has_pool,
        listings.is_furnished,
        listings.has_security,
        listing_facts.first_seen_date,
        listing_facts.days_listed,
        listing_facts.price_change_pct,
        listings.latitude,
        listings.longitude,
        listings.is_location_reliable,
        zones.is_zone_known,
        listings.url
    from {{ ref('fct_listing_lifecycle') }} as listing_facts
    inner join {{ ref('dim_listing') }} as listings
        on listing_facts.listing_key = listings.listing_key
    inner join {{ ref('dim_zone') }} as zones
        on listing_facts.zone_key = zones.zone_key
    where
        listings.property_type = 'departamento'
        and listings.operation = 'venta'
        and listing_facts.lifecycle_status in ('active', 'under_offer')
        and listing_facts.price_usd_per_m2 between {{ var('min_comparable_usd_per_m2') }}
        and {{ var('max_comparable_usd_per_m2') }}

),

final as (

    select
        *,
        case when is_zone_known then count(*) over (partition by zone_key) end as zone_apartments,
        case
            when is_zone_known then round(median(price_usd_per_m2) over (partition by zone_key), 2)
        end as zone_median_usd_per_m2,
        case
            when municipality is not null
                then round(median(price_usd_per_m2) over (partition by department, municipality), 2)
        end as municipality_median_usd_per_m2,
        case
            when is_zone_known
                then round(
                    (price_usd_per_m2 / median(price_usd_per_m2) over (partition by zone_key) - 1) * 100, 1
                )
        end as pct_vs_zone_median
    from apartments

)

select * from final
