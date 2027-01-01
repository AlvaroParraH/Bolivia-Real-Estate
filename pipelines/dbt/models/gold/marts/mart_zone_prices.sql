-- What homes ask for now in each zone, by property type, operation and size band. Each likely home
-- counts once and developments are left out, so a building with many near-identical units does not
-- set the price of its zone. Rows with size_band 'all' cover every size: medians cannot be added up
-- from the bands, and counts must not be summed across them.

with current_listings as (

    select
        listings.listing_key,
        listings.property_key,
        listings.zone_key,
        listings.property_type,
        listings.operation,
        listings.is_in_development,
        listing_facts.last_price_usd as price_usd,
        listing_facts.price_usd_per_m2,
        listing_facts.last_seen_date,
        listing_facts.first_seen_date,
        iff(listings.property_type = 'terreno', listings.land_m2, listings.built_m2) as area_m2
    from {{ ref('fct_listing_lifecycle') }} as listing_facts
    inner join {{ ref('dim_listing') }} as listings
        on listing_facts.listing_key = listings.listing_key
    where
        listing_facts.lifecycle_status in ('active', 'under_offer')
        and listing_facts.price_usd_per_m2 is not null
        and listings.property_type is not null
        and listings.operation is not null
        -- Same limits as mart_apartment_comparables for apartments for sale.
        and (
            listings.property_type != 'departamento'
            or listings.operation != 'venta'
            or listing_facts.price_usd_per_m2 between {{ var('min_comparable_usd_per_m2') }}
            and {{ var('max_comparable_usd_per_m2') }}
        )

),

banded as (

    select
        *,
        case
            when property_type = 'terreno'
                then
                    case
                        when area_m2 < 200 then 'under 200'
                        when area_m2 < 300 then '200-299'
                        when area_m2 < 500 then '300-499'
                        when area_m2 < 1000 then '500-999'
                        else '1000 or more'
                    end
            when area_m2 < 50 then 'under 50'
            when area_m2 < 80 then '50-79'
            when area_m2 < 120 then '80-119'
            when area_m2 < 160 then '120-159'
            when area_m2 < 220 then '160-219'
            when area_m2 < 350 then '220-349'
            else '350 or more'
        end as size_band,
        not is_in_development
        and row_number() over (
            partition by property_key
            order by last_seen_date desc, first_seen_date desc, listing_key asc
        ) = 1 as is_counted
    from current_listings

),

summary as (

    select
        zone_key,
        property_type,
        operation,
        iff(grouping(size_band) = 1, 'all', size_band) as size_band,
        -- Sorts the bands by size, 'all' first.
        iff(grouping(size_band) = 1, 0, min(area_m2)) as size_band_from_m2,
        count_if(is_counted) as homes,
        count_if(is_in_development) as development_listings,
        round(approx_percentile(iff(is_counted, price_usd_per_m2, null), 0.25), 2) as p25_usd_per_m2,
        round(median(iff(is_counted, price_usd_per_m2, null)), 2) as median_usd_per_m2,
        round(approx_percentile(iff(is_counted, price_usd_per_m2, null), 0.75), 2) as p75_usd_per_m2,
        round(median(iff(is_counted, price_usd, null))) as median_price_usd,
        round(median(iff(is_counted, area_m2, null)), 1) as median_area_m2,
        round(median(iff(is_in_development, price_usd_per_m2, null)), 2) as development_median_usd_per_m2
    from banded
    group by grouping sets (
        (zone_key, property_type, operation, size_band),
        (zone_key, property_type, operation)
    )

),

final as (

    select
        md5(
            summary.zone_key || '|' || summary.property_type || '|' || summary.operation || '|'
            || summary.size_band
        ) as zone_price_key,
        summary.zone_key,
        zones.zone_name,
        zones.municipality,
        zones.department,
        summary.property_type,
        summary.operation,
        summary.size_band,
        summary.size_band_from_m2,
        summary.homes,
        summary.homes >= 5 as has_enough_homes,
        summary.p25_usd_per_m2,
        summary.median_usd_per_m2,
        summary.p75_usd_per_m2,
        summary.median_price_usd,
        summary.median_area_m2,
        summary.development_listings,
        summary.development_median_usd_per_m2
    from summary
    inner join {{ ref('dim_zone') }} as zones
        on summary.zone_key = zones.zone_key
    where zones.is_zone_known

)

select * from final
