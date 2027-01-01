-- One row per listing per agency: when it was on the market, how its asking price moved and how it
-- ended. Dates are Bolivian calendar days.

with final as (

    select
        listing_facts.listing_key,
        listings.zone_key,
        listing_facts.source,
        convert_timezone('UTC', 'America/La_Paz', listing_facts.first_seen_at)::date as first_seen_date,
        convert_timezone('UTC', 'America/La_Paz', listing_facts.last_seen_at)::date as last_seen_date,
        convert_timezone('UTC', 'America/La_Paz', listing_facts.gone_since_at)::date as gone_since_date,
        listing_facts.lifecycle_status,
        listing_facts.agency_status,
        convert_timezone('UTC', 'America/La_Paz', listing_facts.status_checked_at)::date
            as status_checked_date,
        listing_facts.is_in_latest_batch,
        listing_facts.batches_seen,
        listing_facts.batches_missed,
        listing_facts.days_listed,
        listing_facts.first_price_usd,
        listing_facts.last_price_usd,
        listing_facts.price_change_usd,
        listing_facts.price_change_pct,
        listing_facts.price_changes,
        listing_facts.price_usd_per_m2
    from {{ ref('int_listing_lifecycle') }} as listing_facts
    inner join {{ ref('dim_listing') }} as listings
        on listing_facts.listing_key = listings.listing_key

)

select * from final
