-- One row per listing per scrape, even when nothing changed: what each listing asked on each date.
-- All four agencies together. The one-row-per-listing summary is fct_listing_lifecycle.

{% set sources = ['c21', 'remax', 'alfa', 'firmacasas'] %}

with scraped as (

    {% for source in sources %}
        select
            source,
            listing_id,
            batch_id,
            scraped_at_utc,
            operation,
            property_type,
            built_m2,
            land_m2,
            price_usd,
            is_price_plausible,
            price_usd_per_m2
        from {{ ref('stg_' ~ source ~ '__listings') }}
        where listing_id is not null
        {% if not loop.last %}union all{% endif %}
    {% endfor %}

),

batches as (

    -- One date per scrape, so a run that crosses midnight is not split in two.
    select
        source,
        batch_id,
        convert_timezone('UTC', 'America/La_Paz', min(scraped_at_utc))::date as scrape_date,
        row_number() over (partition by source order by batch_id) as scrape_number,
        batch_id = max(batch_id) over (partition by source) as is_latest_scrape
    from scraped
    group by source, batch_id

),

priced as (

    -- Previous plausible price in whole dollars, as in int_listing_lifecycle, so bolivianos
    -- conversions do not count as changes.
    select
        *,
        source || ':' || listing_id as listing_key,
        iff(is_price_plausible, round(price_usd, 0), null) as plausible_price_usd,
        lag(iff(is_price_plausible, round(price_usd, 0), null)) ignore nulls over (
            partition by source, listing_id order by batch_id
        ) as previous_price_usd,
        row_number() over (partition by source, listing_id order by batch_id) as appearance_number
    from scraped

),

final as (

    select
        priced.listing_key || ':' || priced.batch_id as listing_history_key,
        priced.listing_key,
        listings.zone_key,
        priced.source,
        priced.batch_id,
        batches.scrape_date,
        batches.scrape_number,
        batches.is_latest_scrape,
        -- Listings in an agency's first scrape were already on the market: not counted as new.
        priced.appearance_number = 1 and batches.scrape_number > 1 as is_new_listing,
        priced.operation,
        priced.property_type,
        priced.built_m2,
        priced.land_m2,
        priced.price_usd,
        priced.is_price_plausible,
        priced.price_usd_per_m2,
        priced.previous_price_usd,
        priced.plausible_price_usd - priced.previous_price_usd as price_change_usd
    from priced
    inner join batches
        on priced.source = batches.source and priced.batch_id = batches.batch_id
    inner join {{ ref('dim_listing') }} as listings
        on priced.listing_key = listings.listing_key

)

select * from final
