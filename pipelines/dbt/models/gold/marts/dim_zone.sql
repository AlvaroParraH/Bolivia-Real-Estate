-- One row per zone within a municipality, named as agents name it, plus one row per municipality
-- for the listings whose zone is unknown.

with listing_zones as (

    select
        coalesce(osm_department, department) as department,
        osm_municipality as municipality,
        market_zone_name
    from {{ ref('int_listing_zone') }}

),

final as (

    select
        {{ zone_dimension_key('department', 'municipality', 'market_zone_name') }} as zone_key,
        -- Spellings that differ only by case or accents share a key: keep the most common one.
        mode(market_zone_name) as zone_name,
        any_value(municipality) as municipality,
        any_value(department) as department,
        count(market_zone_name) > 0 as is_zone_known,
        count(*) as listings
    from listing_zones
    group by 1

)

select * from final
