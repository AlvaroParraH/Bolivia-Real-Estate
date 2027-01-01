# Project profile

This is a local planning seed. Review and update it as project facts are
confirmed. Do not put credentials, tokens, private keys, or sensitive
row-level data here.

## Project

- **Name:** bolivia_real_estate
- **Purpose:** Collect and analyze Bolivian real estate listings and prices
- **Domain:** real_estate
- **Owner/team:** Personal project
- **Primary consumers:** Personal analysis
- **Initial environment:** dev
- **Data sensitivity:** personal_data (Firmacasas `agent_name`, `agent_phone`; all other fields are public listing data)
- **Primary source type:** multiple source types: web scraping (C21, RE/MAX via Playwright; ALFA via plain HTTP) and a public API (Firmacasas)

## Confirm before connecting or deploying

- Source systems, data owner, access approval, and ingestion/replay behavior.
- Approved account/environment, roles, warehouse, database, schema, and object
  ownership for each environment; use the approved local authentication
  mechanism without recording connection values here.
- Data classification, retention, masking, sharing, and consumer access rules.
- Airflow runtime, provider versions, authentication, and release process.
- Testing, CI/CD approvals, rollback, and operational monitoring.

## Decisions and links

- 2026-12-12: ported scrapers, Airflow DAG and dbt staging models from the
  previous `Bolivia-Real-Estate-ETL` project into the `pipelines/` layout.
- Flow: scrapers -> Parquet (temporary folder) -> ±5% completeness check ->
  Azure Blob (`<source>/<batch>/`) only when the check passes.
- Connection settings come from the project-root `.env` (`.env.example` lists
  the names).
- Firmacasas agent columns are kept and documented as PII; masking policy TBD.
- 2026-12-12: first full local scrape: C21 4,789, RE/MAX 1,026, Firmacasas
  718 listings. RE/MAX runner fixed to write one file per city (previously
  all rows went into one file named after the first row's city).
- 2026-12-13: C21 pagination cap (10 pages = 1,000 listings per search)
  removed; the 2026-12-12 batch is missing 605 Santa Cruz listings. Added a
  completeness check against the total shown on each C21 results page.
- 2026-12-13: RE/MAX expanded from houses for sale (1,029 of ~5,750 site
  listings) to the whole site by default (`--scope categories` for per-type
  searches), with the same +/-5% completeness check as C21 using the
  server-reported total (the visible count depends on the map/IP location).
- 2026-12-13: RE/MAX's reported total counts rows per presenting agent
  (~2% duplicate rows). Completeness now validates rows read against the
  total and reports duplicates removed; pagination no longer stops on a page
  made only of duplicates.
- 2026-12-14: added ALFA Inmobiliaria (alfa.bo): one search per site property
  type (7 searches, ~5,100 listings), same +/-5% completeness check against
  "N propiedades encontradas". Reads only
  public result pages, checks robots.txt and waits 1-2 s between requests.
- 2026-12-14: Firmacasas no longer filters on categories 1-10 (missed
  category 11, Depósito, 6 of 723 listings) and now has the same +/-5%
  completeness check against the API `count`.
- 2026-12-14: removed dbt (project, staging models, Airflow tasks and
  dependencies); it will not be used. The pipeline ends at the scraper files in
  Azure Blob; the old models remain in git history (PR #4 and earlier).
- 2026-12-14: scrapers write Parquet instead of CSV (default `--format
  parquet`; `json` kept for inspection). Schemas are typed from each source's
  `Listing` dataclass; pandas was dropped in favour of pyarrow. Earlier
  batches in `data/` are CSV.
- 2026-12-14: runners no longer store files in `data/`. Each batch is written
  to a temporary folder, uploaded to Azure Blob only when every search passes
  the ±5% check, then deleted. Upload is always on (`--upload-azure` removed);
  `--no-upload --output DIR` is for local tests, and `--limit` runs cannot
  upload. Logged blob URLs no longer include the SAS query string.
- 2026-12-14: RE/MAX `city` now comes from the listing's structured
  `location.city.name` (slugified, accents removed). It used to be guessed from
  the URL slug, falling back to its first word, which gave 1,500 of 5,636
  listings in the 2026-12-13 batch a wrong city (`anticretico`, `penthouse`,
  `el`, `santa`, ...). The slug is now only a fallback for known city names.
  The RE/MAX batch uploaded on 2026-12-14 (`remax/20261214_163917/`) predates
  this fix.
- 2026-12-14: restored the original Silver/Gold layer folders
  (`pipelines/dbt/models/silver/staging`, `.../silver/intermediate`,
  `.../gold/marts`) as empty placeholders; dbt itself stays removed.

## Open issues

- No masking policy on Firmacasas `agent_name` / `agent_phone`.
- C21 searches cover 5 type/operation combinations in 8 departments; Pando,
  commercial property types and land for rent are not scraped.
- ALFA cards show one area without saying land or built; prices mix BOB and
  USD (see `currency`).
- Gold has no market-movement tables yet; no schedule on the Airflow DAG (manual trigger only),
  which runs only the listing scrapers.
- Merging to `main` does not deploy dbt to Snowflake; `snow dbt deploy` is run
  by hand.
- Zones: OpenStreetMap has almost no district outlines for Santa Cruz and none
  for Chuquisaca, Tarija, Oruro and Potosí, and listings on default pins (high
  `listings_at_same_point`) only get that pin's zone.
- 2026-12-23: alfa.bo now serves at most 50 pages (600 listings) per search;
  later page numbers repeat page 50. The 2026-12-23 ALFA batch kept 2,819 of
  ~5,100 listings yet passed the check (it counted rows, not unique listings)
  and was moved to `archive/alfa/20261223_111843_incomplete/`. The scraper now
  splits searches above the cap by department, then by price range, and ALFA
  validates unique listings per property type.
- 2026-12-23: Snowflake-managed MCP server for Claude Code (dev):
  `BOLIVIA_REAL_ESTATE.AI.REAL_ESTATE_MCP`, one read-only SQL tool on warehouse
  `REAL_ESTATE_DEV_MCP_WH` (X-Small, 60 s auto-suspend, 5 credits/month via
  `REAL_ESTATE_DEV_MCP_RM`). Access is the service user
  `REAL_ESTATE_DEV_MCP_SVC` with a 30-day PAT restricted to the read-only role
  `REAL_ESTATE_DEV_MCP_READER` (SELECT on `GOLD` only) and an IP network policy.
  Added schemas `GOLD` and `AI` to the existing `BOLIVIA_REAL_ESTATE` database.
  Setup SQL: `infra/snowflake/governance/real_estate_dev_mcp_setup.sql`.
- 2026-12-23: Bronze load from Azure Blob into Snowflake (dev). External stage
  `BOLIVIA_REAL_ESTATE.BRONZE.STG_AZURE_LISTINGS` on the existing storage
  integration `AZURE_BOLIVIA_REAL_ESTATE`, Parquet format `BRONZE.FF_PARQUET`,
  and one append-only table per source: `BRONZE.RAW_C21_LISTINGS`,
  `RAW_REMAX_LISTINGS`, `RAW_ALFA_LISTINGS`, `RAW_FIRMACASAS_LISTINGS` (source
  columns plus `_SOURCE_FILE`, `_FILE_ROW_NUMBER`, `_FILE_LAST_MODIFIED`,
  `_BATCH_ID`, `_LOADED_AT`; grain `PROPERTY_ID` x `_BATCH_ID`). Loaded with
  `infra/snowflake/migrations/bronze/pipelines/load_bronze_listings.sql` as role
  `REAL_ESTATE_DEV_INGESTOR` on `COMPUTE_WH`; reruns skip loaded files. First
  load: batches 2026-12-14 and 2026-12-23 (32,086 rows), counts match the
  scrapers. The account time zone is America/Los_Angeles: convert
  `INSERT_DATETIME` in Silver. The July 2026 batches and the archived
  incomplete ALFA batch were no longer in the container on 2026-12-23.
- 2026-12-24: dbt is back for Silver and Gold, now as a dbt Project on
  Snowflake (reverses the 2026-12-14 removal). Project in `pipelines/dbt/`
  (dbt 2.0.0, the Fusion engine, on Snowflake; dbt Core 1.12.3
  locally for `dbt parse --use-v2-parser`; no packages), deployed with `snow dbt deploy` as object
  `BOLIVIA_REAL_ESTATE.SILVER.BOLIVIA_REAL_ESTATE_DBT` and run as role
  `REAL_ESTATE_DEV_TRANSFORMER` (SELECT on Bronze, CREATE VIEW/TABLE in SILVER
  and GOLD) on `COMPUTE_WH`. `profiles.yml` holds no credentials. Models build
  in the schema named by `+schema` (custom `generate_schema_name`). First model:
  `SILVER.STG_C21__LISTINGS` (view; one row per listing per batch). BOB prices
  convert to USD at the fixed `usd_bob_rate` variable (12).
- ALFA has provided written authorization to collect public property listing
  data for statistical/market analysis. Conditions: at least one second
  between requests (reduced from five), ALFA attribution when publishing statistics, and no
  redistribution of raw data or direct commercial use. The detail scraper
  stores allow-listed listing facts and excludes descriptions, contact details,
  agents and offices. Do not bypass access controls or automate challenges.
- 2026-12-26 to 2026-12-27: listing details for all four agencies, fetched once
  per listing into `BRONZE.RAW_<source>_LISTING_DETAILS` and cleaned in
  `SILVER.STG_<source>__LISTING_DETAILS`.
- 2026-12-29: added `SILVER.INT_LISTING_LIFECYCLE` (one row per listing across
  scrapes). Listings that disappear are `removed_sale`/`removed_rental`, not
  "sold": at C21, which keeps the reason, only about a third of departures were
  closed deals.
- 2026-12-31: a listing needs two missed scrapes in a row to count as removed;
  one miss is `missing_once`, because live listings can be skipped (11 RE/MAX
  listings gone on 2026-12-23 came back).
- 2026-12-31: dropped the experiment of rating finishes from photos (too much
  time and compute for pricing one apartment). Photo URLs are still stored.
- 2026-12-31: added `SILVER.INT_LISTING_DETAILS__UNIFIED` (all agencies' details
  in one shape). C21 construction years entered as an age are converted and
  flagged with `is_year_built_from_age`.
- 2026-12-31: zones from OpenStreetMap (ODbL), stored as dbt seeds, and
  `SILVER.INT_LISTING_ZONE`. `market_zone_name` uses the names agents use, by
  majority vote per OpenStreetMap zone (at least 3 votes and half of them).
  Hiding each listing's own label, the vote agreed with it 79% of the time
  (81% in La Paz).
- 2027-01-01: first Gold tables: `DIM_LISTING`, `DIM_ZONE`,
  `FCT_LISTING_LIFECYCLE` and `MART_APARTMENT_COMPARABLES`. Comparables need an
  asking price of 300-5,000 USD per m² (dbt vars), because some listings filed
  as sales carry rent-sized prices. The repository is public, so the location
  of the apartment being priced is kept out of it.
- 2027-01-01: added `FCT_LISTING_HISTORY` (one row per listing per scrape). Named
  "history" rather than "snapshot" to avoid confusion with dbt snapshots.
- 2027-01-01: added `SILVER.INT_LISTING_PROPERTY` and `GOLD.DIM_PROPERTY`. 74
  pairs of listings joined: 28 across agencies and 46 published again by the
  same agency. 5,721 of 18,401 listings cannot be checked (no reliable pin,
  price or size). Cross-agency repeats proved rare; developments with many
  near-identical units distort medians far more.
- 2027-01-01: added `GOLD.MART_ZONE_PRICES` and the `typical` medians in
  `MART_APARTMENT_COMPARABLES`: each likely home once, developments left out.
- 2027-01-01: Century 21 listings that leave the search results are checked
  again (`run_c21_details.py --recheck-gone`), because C21 keeps the page with
  its final status. Needs a run after each scrape.
  First run: 212 pages, 184 with a final status. Of the C21 listings that left
  since 2026-12-14 and whose ending is known, 76 of 484 for sale closed (16%)
  and 125 of 172 for rent (73%): a departure means far less for sales than for
  rentals.
- 2027-01-01: `pipelines/orchestration/run_weekly.py` runs the weekly update in
  order, by hand for now (not scheduled). Airflow stays unused.
