# Bolivia Real Estate

## Why I built this

I'm selling my apartment, and I wanted to know what price to ask for it.

It turns out that's hard to find out in Bolivia. Nobody publishes how the
housing market is doing. The real estate companies know, because they see
every sale, but they keep that to themselves. So in the end you just go with
whatever number the agent gives you.

I didn't want to do that. The agencies (Century 21, RE/MAX and a few others)
already put all their listings on their websites, so I started scraping them.
With that data I can compare my apartment with similar ones and see what
they're asking per square metre.

I also wanted to know if homes are actually selling. The agencies rarely
say, so I'm using a simple rule: if a property was listed before and is missing
from two scrapes in a row, I count it as off the market. I wait for two because
a single scrape can miss a listing that's still there. Off the market doesn't
always mean sold, since some listings are just taken down, so I read it as the
most that could have sold. Over a few months it should show how fast the market
is moving.

## What it collects

I only read the pages anyone can see without logging in: the search results
on each agency's website.

| Agency | What I read |
|---|---|
| [Century 21](https://c21.com.bo) | The search results for houses and apartments, for sale and for rent, and land for sale, department by department. |
| [RE/MAX](https://remax.bo) | The search results for the whole country. |
| [ALFA](https://alfa.bo) | The search results, one search for each type of property. |
| [Firmacasas](https://firmacasas.com) | The property list, read from the same data the website uses to show it. |

From the search results I get what you'd see on each card: the type of
property, whether it's for sale, for rent or in *anticrético* (the Bolivian
lump-sum lease), the price, the size, the city and the link to the listing.

Where it's possible, I also open each listing's own page once to get the
details the cards leave out, such as parking, amenities, the photos and the
location on the map.

I also use [OpenStreetMap](https://www.openstreetmap.org), the free map anyone
can edit. Its zones, districts and municipalities help me work out where each
listing really is (map data © OpenStreetMap contributors).

## The tools I'm using

**Python** does the scraping. Each agency's website is built differently, so
each one has its own scraper. Century 21 and RE/MAX load their listings in
the browser, so for those I use **Playwright**, which drives a real Chrome
window and reads the page once it has loaded. ALFA and Firmacasas send their
listings straight from the server, so a plain web request is enough.

Every scrape is saved as a file and uploaded to **Azure Blob Storage**. That
way I keep an untouched copy of each scrape, and I can go back to it if I
change my mind about how to clean the data.

From there the files go into **Snowflake**, the database where all the data
lives. Snowflake reads the files straight from Azure, so nothing has to be
downloaded and uploaded again, and it remembers which files it has already
loaded, so running the load twice doesn't create duplicates.

Inside Snowflake the data is kept in three layers, each one a little more
finished than the last:

- **Bronze** is the raw data, exactly as the scrapers saved it, one table per
  agency. Each row also records which file it came from and when it was
  loaded, so I can always trace a number back to the scrape it came from.
- **Silver** is the cleaned data: the same listings, with prices in dollars,
  consistent names and one row per listing per scrape. It's also where the four
  agencies come together, with one row per listing that says how long it has
  been listed, how its price has moved and which neighbourhood it's in.
- **Gold** holds the answers. The first ones are ready: the apartments for sale
  right now that I can compare mine with, and the usual price per square metre
  in each neighbourhood, by type and size. How many listings disappear each month comes
  next, once I have more scrapes.

I keep loading and cleaning apart. The account that loads the raw files can
only add to Bronze, and the one that cleans the data can only read Bronze
and write to Silver and Gold, so a mistake in one step can't wipe out the
work of the other.

It also keeps costs low. Snowflake only charges while it's actually running
a query. I use its smallest size, and it switches itself off after five
minutes without work, so a project like this costs very little to run.

This is how the tables fit together. The `RAW_` tables are Bronze, the
`DIM_`, `FCT_` and `MART_` tables are Gold, and all the others are Silver. Each scrape adds new rows to Bronze, and each Bronze table
is cleaned into one Silver table with the same shape for every agency. Each
agency's listing details, fetched once per listing, are linked to its
listings by the listing id.

The `INT_` tables then put the four agencies together: one follows each listing
from scrape to scrape, one holds its details and one says where it is, using the
`OSM_` tables that come from OpenStreetMap. Gold is built from those: `DIM_`
tables describe the listings, the homes behind them and the zones, the `FCT_` tables hold dates and
prices, and the `MART_` tables are the ones I read. Only the main columns are shown.

```mermaid
erDiagram
    RAW_C21_LISTINGS }o--|| STG_C21__LISTINGS : "cleaned into"
    RAW_REMAX_LISTINGS }o--|| STG_REMAX__LISTINGS : "cleaned into"
    RAW_ALFA_LISTINGS }o--|| STG_ALFA__LISTINGS : "cleaned into"
    RAW_FIRMACASAS_LISTINGS }o--|| STG_FIRMACASAS__LISTINGS : "cleaned into"
    RAW_C21_LISTING_DETAILS }o--|| STG_C21__LISTING_DETAILS : "cleaned into"
    RAW_REMAX_LISTING_DETAILS }o--|| STG_REMAX__LISTING_DETAILS : "cleaned into"
    RAW_ALFA_LISTING_DETAILS }o--|| STG_ALFA__LISTING_DETAILS : "cleaned into"
    RAW_FIRMACASAS_LISTING_DETAILS }o--|| STG_FIRMACASAS__LISTING_DETAILS : "cleaned into"
    RAW_C21_LISTINGS }o--o| RAW_C21_LISTING_DETAILS : "property_id"
    RAW_REMAX_LISTINGS }o--o| RAW_REMAX_LISTING_DETAILS : "property_id"
    RAW_ALFA_LISTINGS }o--o| RAW_ALFA_LISTING_DETAILS : "property_id"
    RAW_FIRMACASAS_LISTINGS }o--o| RAW_FIRMACASAS_LISTING_DETAILS : "property_id"
    STG_C21__LISTINGS }o--o| STG_C21__LISTING_DETAILS : "listing_id"
    STG_REMAX__LISTINGS }o--o| STG_REMAX__LISTING_DETAILS : "listing_id"
    STG_ALFA__LISTINGS }o--o| STG_ALFA__LISTING_DETAILS : "listing_id"
    STG_FIRMACASAS__LISTINGS }o--o| STG_FIRMACASAS__LISTING_DETAILS : "listing_id"
    STG_C21__LISTINGS }o--|| INT_LISTING_LIFECYCLE : "combined into"
    STG_REMAX__LISTINGS }o--|| INT_LISTING_LIFECYCLE : "combined into"
    STG_ALFA__LISTINGS }o--|| INT_LISTING_LIFECYCLE : "combined into"
    STG_FIRMACASAS__LISTINGS }o--|| INT_LISTING_LIFECYCLE : "combined into"
    RAW_C21_LISTING_DETAILS ||--|| STG_C21__LISTING_STATUS_CHECKS : "every check"
    STG_C21__LISTING_STATUS_CHECKS }|--|| INT_LISTING_LIFECYCLE : "how it ended"
    STG_C21__LISTING_DETAILS ||--o| INT_LISTING_DETAILS__UNIFIED : "combined into"
    STG_REMAX__LISTING_DETAILS ||--o| INT_LISTING_DETAILS__UNIFIED : "combined into"
    STG_ALFA__LISTING_DETAILS ||--o| INT_LISTING_DETAILS__UNIFIED : "combined into"
    STG_FIRMACASAS__LISTING_DETAILS ||--o| INT_LISTING_DETAILS__UNIFIED : "combined into"
    INT_LISTING_LIFECYCLE ||--o| INT_LISTING_DETAILS__UNIFIED : "listing_key"
    INT_LISTING_LIFECYCLE ||--|| INT_LISTING_ZONE : "listing_key"
    OSM_ZONES |o--o{ INT_LISTING_ZONE : "nearest zone"
    OSM_DISTRICTS |o--o{ INT_LISTING_ZONE : "lies in"
    OSM_MUNICIPALITIES |o--o{ INT_LISTING_ZONE : "lies in"
    OSM_ZONES ||--o| INT_OSM_ZONE_MARKET_NAMES : "name agents use"
    OSM_ZONES ||--o| ZONE_NAME_OVERRIDES : "fixed by hand"
    INT_LISTING_LIFECYCLE ||--|| FCT_LISTING_LIFECYCLE : "built from"
    INT_LISTING_DETAILS__UNIFIED |o--|| DIM_LISTING : "built from"
    INT_LISTING_ZONE }|--|| DIM_ZONE : "built from"
    DIM_LISTING ||--|| FCT_LISTING_LIFECYCLE : "listing_key"
    DIM_ZONE ||--o{ DIM_LISTING : "zone_key"
    DIM_ZONE ||--o{ FCT_LISTING_LIFECYCLE : "zone_key"
    INT_LISTING_LIFECYCLE ||--|| INT_LISTING_PROPERTY : "listing_key"
    INT_LISTING_PROPERTY }|--|| DIM_PROPERTY : "same home"
    DIM_PROPERTY ||--|{ DIM_LISTING : "property_key"
    DIM_LISTING ||--|{ FCT_LISTING_HISTORY : "listing_key"
    DIM_ZONE ||--o{ FCT_LISTING_HISTORY : "zone_key"
    DIM_ZONE ||--o{ MART_ZONE_PRICES : "zone_key"
    DIM_LISTING ||--o| MART_APARTMENT_COMPARABLES : "listing_key"

    RAW_C21_LISTINGS {
        string PROPERTY_ID "listing id at the agency"
        string _BATCH_ID "which scrape"
        string PROPERTY_TYPE
        string CITY
        number PRICE_AMOUNT
        number LAND_M2
        number CONSTRUCTION_M2
        string URL
        string _SOURCE_FILE "file it came from"
    }
    RAW_REMAX_LISTINGS {
        string PROPERTY_ID
        string _BATCH_ID
        string PROPERTY_TYPE
        string TRANSACTION_TYPE
        string PRICE_TEXT
        float LATITUDE
        float LONGITUDE
        string URL
    }
    RAW_ALFA_LISTINGS {
        string PROPERTY_ID
        string _BATCH_ID
        string PROPERTY_TYPE
        string TRANSACTION_TYPE
        number PRICE_AMOUNT
        string CURRENCY
        string URL
    }
    RAW_FIRMACASAS_LISTINGS {
        string PROPERTY_ID
        string _BATCH_ID
        string PROPERTY_CATEGORY
        string TRANSACTION_TYPE
        number PRICE_AMOUNT
        string CURRENCY
        string URL
    }
    RAW_C21_LISTING_DETAILS {
        string PROPERTY_ID "fetched once per listing"
        string FETCH_STATUS
        float LATITUDE
        float LONGITUDE
        number PARKING_SPACES
        number YEAR_BUILT
        string FEATURES_JSON "amenities"
        string PHOTO_URLS "all photos, as JSON"
    }
    RAW_REMAX_LISTING_DETAILS {
        string PROPERTY_ID "fetched once per listing"
        string FETCH_STATUS
        string LISTING_STATUS "Activa, Vendida, Alquilado..."
        float LATITUDE
        float LONGITUDE
        float PRICE_USD
        string FEATURES_JSON "amenities"
        string PHOTO_URLS "all photos, as JSON"
    }
    RAW_ALFA_LISTING_DETAILS {
        string PROPERTY_ID "fetched once per listing"
        string FETCH_STATUS
        string PROPERTY_SUBTYPE
        number FLOOR_NUMBER
        number YEAR_BUILT
        float LATITUDE
        float LONGITUDE
        string FEATURES_JSON "amenities"
        string PHOTO_URLS "all photos, as JSON"
    }
    RAW_FIRMACASAS_LISTING_DETAILS {
        string PROPERTY_ID "fetched once per listing"
        string FETCH_STATUS
        float OFFER_PRICE
        float BUILT_M2
        number YEAR_BUILT
        float LATITUDE
        float LONGITUDE
        string FEATURES_JSON "amenities"
        string PHOTO_URLS "all photos, as JSON"
    }
    STG_C21__LISTINGS {
        string listing_id PK
        string batch_id PK
        string department
        string property_type "casa, departamento, terreno"
        string operation "venta, alquiler, anticretico"
        number price_usd
        number built_m2
        number land_m2
        number price_usd_per_m2
        boolean is_price_plausible
    }
    STG_REMAX__LISTINGS {
        string listing_id PK
        string batch_id PK
        string department
        number price_usd
        number price_usd_per_m2
    }
    STG_ALFA__LISTINGS {
        string listing_id PK
        string batch_id PK
        string department
        number price_usd
        number price_usd_per_m2
    }
    STG_FIRMACASAS__LISTINGS {
        string listing_id PK
        string batch_id PK
        string department
        number price_usd
        number price_usd_per_m2
    }
    STG_C21__LISTING_DETAILS {
        string listing_id PK
        string municipality
        float latitude
        float longitude
        number parking_spaces
        number year_built
        boolean has_private_pool
        boolean has_elevator
        variant photo_urls
    }
    STG_REMAX__LISTING_DETAILS {
        string listing_id PK
        string listing_status "sold and rented signal"
        string zone_name
        float latitude
        float longitude
        number price_usd
        boolean has_pool
        boolean has_parking
        variant photo_urls
    }
    STG_ALFA__LISTING_DETAILS {
        string listing_id PK
        string property_subtype
        string zone_name
        number floor_number
        number year_built
        boolean has_elevator
        boolean has_security
        variant photo_urls
    }
    STG_FIRMACASAS__LISTING_DETAILS {
        string listing_id PK
        string zone_name
        number built_m2
        number year_built
        boolean has_pool
        boolean has_security
        variant photo_urls
    }
    STG_C21__LISTING_STATUS_CHECKS {
        string status_check_key PK
        string listing_id
        timestamp checked_at_utc
        string listing_status "for sale, closed, expired..."
    }
    INT_LISTING_LIFECYCLE {
        string listing_key PK "agency and listing id"
        string lifecycle_status "active, missing_once, removed_sale..."
        timestamp first_seen_at
        timestamp last_seen_at
        number batches_missed "scrapes missed in a row"
        number first_price_usd
        number last_price_usd
        number price_changes
    }
    INT_LISTING_DETAILS__UNIFIED {
        string listing_key PK
        string property_type
        float latitude
        float longitude
        number bedrooms
        number parking_spaces
        number year_built
        boolean has_elevator
        variant photo_urls
    }
    INT_LISTING_ZONE {
        string listing_key PK
        string market_zone_name "the name agents use"
        string market_zone_source "where that name came from"
        string osm_zone_name
        string osm_district_name
        string osm_municipality
    }
    INT_OSM_ZONE_MARKET_NAMES {
        string osm_zone_id PK
        string osm_zone_name
        string agent_zone_name "most used by agents"
        string market_zone_name
        number listings
    }
    OSM_ZONES {
        string osm_id PK
        string zone_name
        float latitude "centre of the zone"
        float longitude
        string municipality
    }
    OSM_DISTRICTS {
        string osm_id PK
        string district_name
        string outline_wkt "its borders"
    }
    OSM_MUNICIPALITIES {
        string osm_id PK
        string municipality_name
        string department
        string outline_wkt "its borders"
    }
    ZONE_NAME_OVERRIDES {
        string osm_zone_id PK
        string market_zone_name
    }
    INT_LISTING_PROPERTY {
        string listing_key PK
        string property_key "the home it belongs to"
        string match_type "single, cross_agency, repost"
        boolean is_in_development
    }
    DIM_PROPERTY {
        string property_key PK
        number listings
        number agencies
        boolean is_listed_now
        number lowest_price_now_usd
    }
    DIM_LISTING {
        string listing_key PK
        string property_key FK
        string zone_key FK
        string property_type
        string operation
        number built_m2
        number bedrooms
        boolean is_location_reliable
    }
    DIM_ZONE {
        string zone_key PK
        string zone_name
        string municipality
        string department
    }
    FCT_LISTING_LIFECYCLE {
        string listing_key PK
        string zone_key FK
        date first_seen_date
        date gone_since_date
        string lifecycle_status
        number last_price_usd
        number price_usd_per_m2
    }
    FCT_LISTING_HISTORY {
        string listing_history_key PK "one per listing per scrape"
        string listing_key FK
        string zone_key FK
        date scrape_date
        boolean is_new_listing
        number price_usd
        number price_change_usd
    }
    MART_ZONE_PRICES {
        string zone_price_key PK
        string zone_key FK
        string property_type
        string operation
        string size_band
        number homes
        number median_usd_per_m2
    }
    MART_APARTMENT_COMPARABLES {
        string listing_key PK
        string zone_name
        number price_usd_per_m2
        number zone_typical_usd_per_m2 "without developments"
        number pct_vs_zone_typical "above or below its zone"
    }
```

**dbt** turns those raw tables into clean ones. With dbt, every cleaning step
is a SQL file kept in this repository, so the rules are written down, they
change through pull requests like any other code, and I can rebuild every
table from the raw data whenever I change one.

This is where most of the real work happens:

- Prices in bolivianos are converted to dollars, at a rate I set in one
  place (12 bolivianos per dollar for now).
- Property types get the same names across agencies: a "Penthouse", a
  "Dúplex" and a "Condominio / Departamento" all count as an apartment.
- Department and city names are spelled the same way everywhere.
- Each agency's columns are lined up, so the four can be compared.
- Prices that can't be right are flagged, and the price per square metre
  is worked out from the built area, or the land area for a plot.
- Each listing is followed from one scrape to the next: when it first showed
  up, whether the price moved, and whether it's still there. When an agency
  says on the listing's page that it was sold or rented, I use that instead of
  guessing. Century 21 keeps those pages up, so when one of its listings
  disappears I go back to see how it ended.
- Each listing gets a neighbourhood: the one its agency gives, or else the one
  closest to its spot on the map. OpenStreetMap often splits the city into
  smaller zones than people do, so I name each zone the way most agents do:
  what the map calls "Huantaqui 2", they call Achumani.
- The same home can be listed twice, by two agencies or by one that takes it
  down and publishes it again. When I'm fairly sure it's the same one, it counts
  once. New buildings full of near-identical apartments are marked, so they
  don't drag the prices of a whole neighbourhood.

dbt also tests the results every time it runs. It checks, for example, that
no listing shows up twice in the same scrape, and it warns me when an
agency's data hasn't been loaded in more than ten days.

dbt runs inside Snowflake itself, as a
[dbt project on Snowflake](https://docs.snowflake.com/en/user-guide/data-engineering/dbt-projects-on-snowflake).
I deploy the project to Snowflake and Snowflake runs it, so there's no
separate server to look after and no password stored anywhere. The run uses
the permissions of whoever starts it.

Once a week, one command does everything in order: it scrapes the four agencies,
loads the files, opens the new listings and rebuilds the clean tables. If a step
fails it stops there, so I never build on half a scrape.

I manage the Python packages with **uv**, and the SQL is checked with
**SQLFluff** before it goes in.
