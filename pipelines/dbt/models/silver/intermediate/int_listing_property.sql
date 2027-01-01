-- Which listings are likely the same home: one row per listing, with the property it belongs to.
-- Two listings are joined only when they are each other's single candidate, in one of two cases:
--   * cross_agency: two agencies, same type, operation and bedrooms, near-equal size and price, pins
--     close together, no floor that differs, and not among many near-identical units;
--   * repost: one agency, the same pin, size and bedrooms, and the second listing appeared only
--     after the first was last seen (taken down and published again under a new id).
-- Identical units in one building look like repeats but are different homes, so listings with many
-- near-identical neighbours are flagged as a development instead of being merged.

{{ config(materialized='table') }}

{% set h3_resolution = 9 %}  {# hexagons about 350 m across; one ring covers max_distance_m #}
{% set max_distance_m = 150 %}
{% set max_price_gap = 0.03 %}
{% set repost_distance_m = 25 %}
{% set repost_price_gap = 0.05 %}
{% set similar_distance_m = 100 %}
{% set min_similar_units = 4 %}
{% set label_rounds = 3 %}  {# links followed from a listing; each pass reaches one step further #}

with listings as (

    select
        all_listings.listing_key,
        all_listings.source,
        all_listings.property_type,
        all_listings.operation,
        all_listings.first_seen_at,
        all_listings.last_seen_at,
        all_listings.last_price_usd as price_usd,
        coalesce(all_listings.bedrooms, details.bedrooms, -1) as bedrooms,
        coalesce(all_listings.bathrooms, details.bathrooms) as bathrooms,
        details.floor_number,
        case
            when all_listings.property_type = 'terreno' then coalesce(all_listings.land_m2, details.land_m2)
            else coalesce(all_listings.built_m2, details.built_m2)
        end as area_m2,
        case
            when
                zones.has_coordinates
                and zones.listings_at_same_point <= {{ var('max_listings_at_same_point') }}
                and coalesce(zones.is_department_match, true)
                then st_makepoint(zones.longitude, zones.latitude)
        end as geo_point
    from {{ ref('int_listing_lifecycle') }} as all_listings
    inner join {{ ref('int_listing_zone') }} as zones
        on all_listings.listing_key = zones.listing_key
    left join {{ ref('int_listing_details__unified') }} as details
        on all_listings.listing_key = details.listing_key

),

comparable as (

    -- Only listings with a real pin, a price and a believable size can be matched.
    select
        *,
        h3_point_to_cell(geo_point, {{ h3_resolution }}) as h3_cell
    from listings
    where geo_point is not null and price_usd > 0 and area_m2 >= 15

),

nearby_cells as (

    select
        comparable.*,
        cells.value::number as nearby_cell
    from comparable,
        lateral flatten(input => h3_grid_disk(comparable.h3_cell, 1)) as cells

),

pairs as (

    -- Every listing with each listing of the same type and operation close to it, both ways round.
    select
        a.listing_key,
        b.listing_key as other_key,
        a.source,
        b.source as other_source,
        a.bedrooms = b.bedrooms as is_same_bedrooms,
        coalesce(a.bathrooms = b.bathrooms, false) as is_same_bathrooms,
        coalesce(a.floor_number != b.floor_number, false) as is_floor_different,
        abs(a.area_m2 - b.area_m2) as area_gap_m2,
        b.area_m2 / a.area_m2 as area_ratio,
        (b.price_usd / b.area_m2) / (a.price_usd / a.area_m2) as price_m2_ratio,
        abs(a.price_usd - b.price_usd) / greatest(a.price_usd, b.price_usd) as price_gap,
        a.last_seen_at < b.first_seen_at or b.last_seen_at < a.first_seen_at as is_sequential,
        st_distance(a.geo_point, b.geo_point) as distance_m
    from nearby_cells as a
    inner join comparable as b
        on
            a.nearby_cell = b.h3_cell
            and a.property_type = b.property_type
            and a.operation = b.operation
            and a.listing_key != b.listing_key
    where b.area_m2 between a.area_m2 * 0.85 and a.area_m2 * 1.15 or abs(a.area_m2 - b.area_m2) <= 1

),

similar_units as (

    select
        listing_key,
        count(*) as similar_units_nearby
    from pairs
    where
        distance_m <= {{ similar_distance_m }}
        and area_ratio between 0.9 and 1.1
        and price_m2_ratio between 0.85 and 1.15
    group by listing_key

),

candidates as (

    select
        pairs.listing_key,
        pairs.other_key,
        pairs.source,
        pairs.other_source,
        pairs.is_same_bathrooms,
        pairs.price_gap,
        pairs.is_floor_different,
        iff(pairs.source = pairs.other_source, 'repost', 'cross_agency') as match_type
    from pairs
    where
        pairs.is_same_bedrooms
        and pairs.area_gap_m2 <= 1
        and (
            (
                pairs.source != pairs.other_source
                and pairs.distance_m <= {{ max_distance_m }}
                and pairs.price_gap <= {{ max_price_gap }}
            )
            or (
                pairs.source = pairs.other_source
                and pairs.is_sequential
                and pairs.distance_m <= {{ repost_distance_m }}
                and pairs.price_gap <= {{ repost_price_gap }}
            )
        )

),

counted as (

    select
        *,
        count(*) over (partition by listing_key, other_source, match_type) as candidates_for_listing,
        count(*) over (partition by other_key, source, match_type) as candidates_for_other
    from candidates

),

links as (

    select
        counted.listing_key,
        counted.other_key,
        counted.match_type,
        iff(counted.price_gap <= 0.01 and counted.is_same_bathrooms, 'high', 'medium') as match_confidence
    from counted
    left join similar_units as own_units
        on counted.listing_key = own_units.listing_key
    left join similar_units as other_units
        on counted.other_key = other_units.listing_key
    where
        counted.candidates_for_listing = 1
        and counted.candidates_for_other = 1
        and not counted.is_floor_different
        and (
            counted.match_type = 'repost'
            or (
                coalesce(own_units.similar_units_nearby, 0) < {{ min_similar_units }}
                and coalesce(other_units.similar_units_nearby, 0) < {{ min_similar_units }}
            )
        )

),

label_0 as (

    select
        listing_key,
        listing_key as property_key
    from listings

),

{% for round in range(1, label_rounds + 1) %}
    label_{{ round }} as (

        -- Linked listings take the smallest listing_key among them as their property_key.
        select
            own.listing_key,
            least(own.property_key, coalesce(min(linked.property_key), own.property_key)) as property_key
        from label_{{ round - 1 }} as own
        left join links
            on own.listing_key = links.listing_key
        left join label_{{ round - 1 }} as linked
            on links.other_key = linked.listing_key
        group by own.listing_key, own.property_key

    ),
{% endfor %}

link_summary as (

    select
        listing_key,
        listagg(distinct match_type, '+') within group (order by match_type) as match_type,
        iff(boolor_agg(match_confidence = 'medium'), 'medium', 'high') as match_confidence
    from links
    group by listing_key

),

final as (

    select
        labels.listing_key,
        labels.property_key,
        coalesce(link_summary.match_type, 'single') as match_type,
        link_summary.match_confidence,
        comparable.listing_key is not null as is_matchable,
        iff(comparable.listing_key is not null, coalesce(similar_units.similar_units_nearby, 0), null)
            as similar_units_nearby,
        coalesce(similar_units.similar_units_nearby, 0) >= {{ min_similar_units }} as is_in_development
    from label_{{ label_rounds }} as labels
    left join link_summary
        on labels.listing_key = link_summary.listing_key
    left join comparable
        on labels.listing_key = comparable.listing_key
    left join similar_units
        on labels.listing_key = similar_units.listing_key

)

select * from final
