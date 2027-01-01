-- One row per listing per agency: when it appeared and was last seen in the search
-- results, how its asking price moved, and whether it is active, closed or gone.
-- A listing missing from its agency's latest scrape is marked missing_once; only when it is
-- missing from the last two scrapes in a row is it marked removed (removed_sale or
-- removed_rental), because a single scrape can skip a live listing. The agency's own detail
-- status, where there is one, takes precedence. Removed is not the
-- same as sold: agencies also delete expired or withdrawn listings (C21, which keeps the
-- reason, shows only about a third of departures are closed deals).

{% set sources = ['c21', 'remax', 'alfa', 'firmacasas'] %}

with listings as (

    {% for source in sources %}
        select
            source,
            listing_id,
            batch_id,
            scraped_at_utc,
            operation,
            property_type,
            department,
            location_text,
            price_usd,
            is_price_plausible,
            built_m2,
            land_m2,
            price_usd_per_m2,
            bedrooms,
            bathrooms,
            url
        from {{ ref('stg_' ~ source ~ '__listings') }}
        where listing_id is not null
        {% if not loop.last %}union all{% endif %}
    {% endfor %}

),

details as (

    -- Agency status as last seen: C21 pages are checked again once a listing leaves; for the others
    -- it is a one-time snapshot from when the details were fetched.
    {% for source in sources %}
        select
            '{{ source }}' as source,
            listing_id,
            fetch_status as detail_fetch_status,
            {% if source == 'c21' %}checked_at_utc{% else %}fetched_at_utc{% endif %} as status_checked_at,
            {% if source in ['c21', 'remax'] %}listing_status{% else %}null::varchar{% endif %} as agency_status
        {% if source == 'c21' %}
            from {{ ref('stg_c21__listing_status_checks') }}
            where is_current_status
        {% else %}
            from {{ ref('stg_' ~ source ~ '__listing_details') }}
            where listing_id is not null
        {% endif %}
        {% if not loop.last %}union all{% endif %}
    {% endfor %}

),

batches as (

    -- Every scrape per agency, in order, with the time it ran.
    select
        source,
        batch_id,
        min(scraped_at_utc) as batch_at_utc,
        lead(batch_id) over (partition by source order by batch_id) as next_batch_id,
        lead(min(scraped_at_utc)) over (partition by source order by batch_id) as next_batch_at_utc,
        batch_id = max(batch_id) over (partition by source) as is_latest_batch,
        -- Scrapes run after this one, so a listing last seen here has missed this many.
        count(*) over (partition by source) - row_number() over (partition by source order by batch_id)
            as later_batches
    from listings
    group by source, batch_id

),

prices as (

    -- Plausible prices only, rounded to whole dollars so BOB conversions do not count as changes.
    select
        source,
        listing_id,
        batch_id,
        round(price_usd, 0) as price_usd,
        lag(round(price_usd, 0)) over (
            partition by source, listing_id order by batch_id
        ) as previous_price_usd
    from listings
    where price_usd is not null and is_price_plausible

),

price_summary as (

    select
        source,
        listing_id,
        min_by(price_usd, batch_id) as first_price_usd,
        max_by(price_usd, batch_id) as last_price_usd,
        count_if(previous_price_usd is not null and price_usd != previous_price_usd) as price_changes
    from prices
    group by source, listing_id

),

presence as (

    select
        listings.source,
        listings.listing_id,
        min(listings.batch_id) as first_seen_batch,
        min(listings.scraped_at_utc) as first_seen_at,
        max(listings.batch_id) as last_seen_batch,
        max(listings.scraped_at_utc) as last_seen_at,
        count(distinct listings.batch_id) as batches_seen
    from listings
    group by listings.source, listings.listing_id

),

latest_attributes as (

    -- Description from the most recent scrape that showed the listing.
    select
        source,
        listing_id,
        operation,
        property_type,
        department,
        location_text,
        built_m2,
        land_m2,
        price_usd_per_m2,
        bedrooms,
        bathrooms,
        url
    from listings
    qualify row_number() over (partition by source, listing_id order by batch_id desc) = 1

),

joined as (

    select
        presence.source || ':' || presence.listing_id as listing_key,
        presence.source,
        presence.listing_id,
        presence.first_seen_batch,
        presence.first_seen_at,
        presence.last_seen_batch,
        presence.last_seen_at,
        presence.batches_seen,
        last_batch.is_latest_batch as is_in_latest_batch,
        last_batch.later_batches as batches_missed,
        last_batch.next_batch_id as gone_since_batch,
        last_batch.next_batch_at_utc as gone_since_at,
        datediff('day', presence.first_seen_at, presence.last_seen_at) as days_listed,
        price_summary.first_price_usd,
        price_summary.last_price_usd,
        price_summary.last_price_usd - price_summary.first_price_usd as price_change_usd,
        round(
            (price_summary.last_price_usd - price_summary.first_price_usd)
            / nullif(price_summary.first_price_usd, 0) * 100,
            2
        ) as price_change_pct,
        coalesce(price_summary.price_changes, 0) as price_changes,
        latest_attributes.operation,
        latest_attributes.property_type,
        latest_attributes.department,
        latest_attributes.location_text,
        latest_attributes.built_m2,
        latest_attributes.land_m2,
        latest_attributes.price_usd_per_m2,
        latest_attributes.bedrooms,
        latest_attributes.bathrooms,
        latest_attributes.url,
        details.agency_status,
        details.status_checked_at,
        details.detail_fetch_status,
        case
            when details.agency_status in ('Venta Aceptada/Vendida') then 'sold'
            when details.agency_status in ('Alquilado', 'Anticrético Realizado') then 'rented'
            when details.agency_status = 'cerrada' then 'closed'
            when
                details.agency_status in ('Oferta/Reserva', 'Propuesta', 'conContratoFirmado', 'conIntencion')
                then 'offer'
            when details.agency_status in ('expirada', 'cancelada') then 'withdrawn'
        end as agency_status_group
    from presence
    inner join batches as last_batch
        on
            presence.source = last_batch.source
            and presence.last_seen_batch = last_batch.batch_id
    left join price_summary
        on
            presence.source = price_summary.source
            and presence.listing_id = price_summary.listing_id
    left join latest_attributes
        on
            presence.source = latest_attributes.source
            and presence.listing_id = latest_attributes.listing_id
    left join details
        on
            presence.source = details.source
            and presence.listing_id = details.listing_id

),

final as (

    select
        joined.* exclude (agency_status_group),
        case
            -- 1. The agency itself reports the deal as done.
            when joined.agency_status_group = 'sold' then 'sold_confirmed'
            when joined.agency_status_group = 'rented' then 'rented_confirmed'
            when joined.agency_status_group = 'closed' and joined.operation = 'venta' then 'sold_confirmed'
            when joined.agency_status_group = 'closed' then 'rented_confirmed'
            -- 2. Still in the latest scrape.
            when joined.is_in_latest_batch and joined.agency_status_group = 'offer' then 'under_offer'
            when joined.is_in_latest_batch then 'active'
            -- 3. Gone from the latest scrape.
            when joined.agency_status_group = 'withdrawn' then 'withdrawn'
            -- A single miss can be a scrape gap: wait for a second scrape before calling it removed.
            when joined.batches_missed = 1 then 'missing_once'
            when joined.operation in ('alquiler', 'anticretico') then 'removed_rental'
            else 'removed_sale'
        end as lifecycle_status
    from joined

)

select * from final
