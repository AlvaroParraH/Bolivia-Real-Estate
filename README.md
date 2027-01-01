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

This is the path the data takes, from the websites to the tables I read. Each
arrow means "is used to build". The four agencies go through the same steps, so
their tables share a box.

```mermaid
flowchart TB
    WEB(["Agency websites"]) --> AZURE[("Azure Blob Storage")]
    AZURE --> RAW_L & RAW_D
    OSM(["OpenStreetMap"]) --> OSM_T
    HAND(["Lists I keep by hand"]) --> PLACES & OVERRIDES

    subgraph BRONZE["Bronze: as scraped"]
        RAW_L["<b>Search results</b><br/>RAW_C21_LISTINGS<br/>RAW_REMAX_LISTINGS<br/>RAW_ALFA_LISTINGS<br/>RAW_FIRMACASAS_LISTINGS"]
        RAW_D["<b>Listing pages</b><br/>RAW_C21_LISTING_DETAILS<br/>RAW_REMAX_LISTING_DETAILS<br/>RAW_ALFA_LISTING_DETAILS<br/>RAW_FIRMACASAS_LISTING_DETAILS"]
    end

    subgraph SILVER["Silver: cleaned and combined"]
        STG_L["<b>Clean search results</b><br/>STG_C21__LISTINGS<br/>STG_REMAX__LISTINGS<br/>STG_ALFA__LISTINGS<br/>STG_FIRMACASAS__LISTINGS"]
        STG_D["<b>Clean listing pages</b><br/>STG_C21__LISTING_DETAILS<br/>STG_REMAX__LISTING_DETAILS<br/>STG_ALFA__LISTING_DETAILS<br/>STG_FIRMACASAS__LISTING_DETAILS"]
        CHECKS["<b>How Century 21 listings ended</b><br/>STG_C21__LISTING_STATUS_CHECKS"]
        PLACES["<b>City to department</b><br/>PLACE_DEPARTMENTS"]
        OSM_T["<b>Map</b><br/>OSM_ZONES<br/>OSM_DISTRICTS<br/>OSM_MUNICIPALITIES"]
        OVERRIDES["<b>Zone name fixes</b><br/>ZONE_NAME_OVERRIDES"]
        LIFE["<b>Each listing over time</b><br/>INT_LISTING_LIFECYCLE"]
        DETAILS["<b>Details, all agencies</b><br/>INT_LISTING_DETAILS__UNIFIED"]
        ZONE["<b>Where each listing is</b><br/>INT_LISTING_ZONE"]
        PROP["<b>Likely the same home</b><br/>INT_LISTING_PROPERTY"]
        NAMES["<b>Zone names to review</b><br/>INT_OSM_ZONE_MARKET_NAMES"]
    end

    subgraph GOLD["Gold: the answers"]
        D_LISTING["<b>Listings</b><br/>DIM_LISTING"]
        D_ZONE["<b>Zones</b><br/>DIM_ZONE"]
        D_PROPERTY["<b>Homes</b><br/>DIM_PROPERTY"]
        F_LIFE["<b>Dates, prices, status</b><br/>FCT_LISTING_LIFECYCLE"]
        F_HISTORY["<b>Price at every scrape</b><br/>FCT_LISTING_HISTORY"]
        MARTS["<b>What I read</b><br/>MART_APARTMENT_COMPARABLES<br/>MART_ZONE_PRICES"]
    end

    RAW_L --> STG_L
    RAW_D --> STG_D & CHECKS
    PLACES --> STG_L & STG_D
    STG_L & STG_D & CHECKS --> LIFE
    STG_D --> DETAILS
    LIFE & DETAILS & OSM_T & OVERRIDES --> ZONE
    LIFE & DETAILS & ZONE --> PROP
    ZONE & OSM_T & OVERRIDES --> NAMES
    LIFE & DETAILS & ZONE & PROP --> D_LISTING
    ZONE --> D_ZONE
    LIFE & D_LISTING --> F_LIFE
    STG_L & D_LISTING --> F_HISTORY
    PROP & D_LISTING & F_LIFE --> D_PROPERTY
    D_LISTING & D_ZONE & F_LIFE --> MARTS

    classDef outside fill:#e8eaed,stroke:#5f6368,color:#202124
    classDef bronze fill:#f3dcc6,stroke:#a8642a,color:#3b2310
    classDef silver fill:#e3e8ee,stroke:#66788a,color:#1f2a35
    classDef gold fill:#fbeeb8,stroke:#b58a00,color:#3d2f00
    class WEB,AZURE,OSM,HAND outside
    class RAW_L,RAW_D bronze
    class STG_L,STG_D,CHECKS,PLACES,OSM_T,OVERRIDES,LIFE,DETAILS,ZONE,PROP,NAMES silver
    class D_LISTING,D_ZONE,D_PROPERTY,F_LIFE,F_HISTORY,MARTS gold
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
