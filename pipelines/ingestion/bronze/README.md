# Bronze ingestion: listing scrapers

Ported from `Bolivia-Real-Estate-ETL`. Each source has a scraper module (how to
collect) and a runner script (CLI). All runners publish through `publish.py`.

| Source | Module | Runner | Method | What it collects by default |
|---|---|---|---|---|
| Century 21 (c21.com.bo) | `c21_scraper.py` | `run_c21.py` | Playwright (headless Chromium) | 40 searches: 8 departments (all but Pando) x {houses for sale, houses for rent, apartments for sale, apartments for rent, land for sale}; houses include houses in condominiums |
| RE/MAX (remax.bo) | `remax_scraper.py` | `run_remax.py` | Playwright, reads the server-rendered page data | Whole site (`/search/`): every property and transaction type, all of Bolivia (~5,750 listings). `--scope categories` instead runs 8 searches: houses/apartments/land for sale and rent, houses/apartments in anticretico |
| Firmacasas (firmacasas.com) | `firmacasas_scraper.py` | `run_firmacasas.py` | Public JSON API | Everything: no category or transaction-type filter, so all categories (including `Depósito`, and any category the site adds later, labelled `Unknown (<id>)`) and sale, rent and anticretico, all cities |
| ALFA (alfa.bo) | `alfa_scraper.py` | `run_alfa.py` | Plain HTTP, parses the server-rendered results grid (no browser) | 7 searches, one per site property type (Departamento, Casa, Terreno, Oficina, Local Comercial, Galpón o Industrial, Otro); together they cover the whole catalogue (~5,100 listings). A type above the site's 600-result cap is split by department and price range ([site cap](#alfa-600-result-site-cap)) |
| Century 21 listing details | `c21_detail_scraper.py` | `run_c21_details.py` | Plain HTTP, each listing page's JSON (`<url>?json=true`) | Every C21 listing in Bronze that has no details yet, **once per listing** ([Listing details](#listing-details-c21-remax-firmacasas-alfa)) |
| RE/MAX listing details | `remax_detail_scraper.py` | `run_remax_details.py` | Plain HTTP, the listing JSON in each page's `data-page` attribute (no browser) | Every RE/MAX listing in Bronze that has no details yet, **once per listing** |
| Firmacasas listing details | `firmacasas_detail_scraper.py` | `run_firmacasas_details.py` | Public JSON API (`/api/properties/property/<id>/`) | Every Firmacasas listing in Bronze that has no details yet, **once per listing** |
| ALFA listing details | `alfa_detail_scraper.py` | `run_alfa_details.py` | Plain HTTP; parses JSON-LD and labeled public property specifications | Every ALFA listing in Bronze without details, once per listing |

Shared modules:

- `publish.py`: writes the batch to a temporary folder, runs the completeness
  check and uploads to Azure Blob only when it passes (see
  [Publishing](#publishing-upload-only-when-the-check-passes)).
- `completeness.py`: the ±5% completeness validator.
- `parquet_export.py`: typed Parquet writer.
- `azure_blob_uploader.py`: Azure settings check and upload.
- `detail_runner.py`: shared run flow of the listing-detail tools (to-do list, parts, upload, load, lock).
- `detail_common.py`: helpers shared by the detail scrapers.

## Run

From the project root, after `uv sync` and `uv run playwright install chromium`:

```bash
# Full run: scrape, check, upload to Azure Blob (needs the AZURE_* settings)
uv run --env-file .env pipelines/ingestion/bronze/run_c21.py
uv run --env-file .env pipelines/ingestion/bronze/run_remax.py
uv run --env-file .env pipelines/ingestion/bronze/run_firmacasas.py
uv run --env-file .env pipelines/ingestion/bronze/run_alfa.py

# ALFA details: fetches public listing pages under the written authorization conditions
uv run --env-file .env pipelines/ingestion/bronze/run_alfa_details.py

# Local test run: no upload, files kept in a folder of your choice
uv run pipelines/ingestion/bronze/run_alfa.py --limit 25 --no-upload --output /tmp/alfa_test
```

`UV_ENV_FILE` may be set in your shell so that `uv run` loads `.env` on its
own; leaving out `--env-file` does **not** keep a run away from Azure. Use
`--no-upload` for any run that must not upload.

Typical full-run duration: C21 ~8 min, Firmacasas ~1.5 min, ALFA ~15 min
(about 430 pages plus a few dozen split-search first pages, with a deliberate
1-2 s pause between requests), RE/MAX ~7 min
for 52 pages before 2026-12-13 (pages no longer wait for the map to load, so
the whole-site run is faster per page).

### Options (all runners)

| Option | Meaning |
|---|---|
| `--format {parquet,json}` | Output format. **Default is `parquet`**; `json` is for inspecting a run by eye. CSV output was removed on 2026-12-14. |
| `--limit N` | Stop after N listings in total (quick tests). Must be combined with `--no-upload`: a partial batch is never uploaded. |
| `--output DIR` | Also keep the files in `DIR/<timestamp>/`. Default: none; files go to a temporary folder that is deleted after the upload. |
| `--no-upload` | Skip the Azure upload (requires `--output`). |
| `--azure-container NAME` | Container (default: `AZURE_STORAGE_CONTAINER`). |
| `--azure-prefix PATH` | Blob prefix (default: `<source>/<batch>`). |
| `--url URL` | C21 / RE/MAX only: scrape this search URL instead of the defaults (RE/MAX: repeatable). |
| `--scope {all,categories}` | RE/MAX only: whole-site search (default) or the 8 category searches. |
| `--type ID` | ALFA only: scrape only this property type id (1-7, see `PROPERTY_TYPES` in `alfa_scraper.py`); repeatable. |
| `--completeness-tolerance F` | All runners: accepted deviation from the site total (default `0.05` = ±5%). |
| `--allow-incomplete` | All runners: upload even when the completeness check fails (also allows uploading a `--limit` run). |
| `--skip-map-details` | C21 only. Currently has no effect: the detail-page map enrichment is commented out in `c21_scraper.py`. |
| `--city-id ID` | Firmacasas only: restrict to a Firmacasas city id; repeatable. |

## Completeness check (all sources)

These sites report how many listings match a search. The scrapers read that
total on page 1, follow pagination to the last page, and validate the scraped
count with `validate_completeness()` in `completeness.py`:

- **C21:** the results heading, e.g.
  `1.137 Departamentos y Penthouses en Venta Santa Cruz` (100 listings per page).
- **RE/MAX:** `listingsData.total` in the server-rendered page data (20 listings
  per page). This is the number shown as "Inmuebles en RE/MAX en Bolivia:
  5756 Resultado(s)" when the map shows all of Bolivia. The visible text itself
  is not used: after loading, the site geolocates the visitor by IP and
  recounts only listings inside the map area (e.g. 3,341 around Santa Cruz),
  regardless of the search URL.
- **ALFA:** the results indicator `5105 propiedades encontradas` above the
  filtered grid (12 listings per page), per property-type search. The
  unfiltered `/propiedades` page shows carousels instead of the grid, which
  is why the scraper always filters by type. ALFA's total counts unique
  listings, so ALFA validates **unique** listings per type, not rows read
  (see [ALFA: 600-result site cap](#alfa-600-result-site-cap)).
- **Firmacasas:** `count` in the filter API response (10 listings per page),
  for the same filter the scraper sends (none by default; `--city-id` narrows
  both). Until 2026-12-14 the scraper filtered on categories 1-10 and missed
  category 11 (`Depósito`, 6 listings).

**What is validated** (C21, RE/MAX, Firmacasas): the number of result **rows** the site returned
(before de-duplication), because that is what the site's total counts. RE/MAX
lists a property once per presenting agent, so a shared listing appears as 2-3
rows with the same id (e.g. 5,762 rows = 5,642 unique listings on
2026-12-13). The scrapers keep each listing once (by id) and report the
duplicate rows removed separately. Pagination continues through pages that
contain only already-seen rows and stops only at a page with no rows.

The acceptance interval is:

    accepted = [total x (1 - tolerance), total x (1 + tolerance)]

The default tolerance is 5% (`--completeness-tolerance 0.05`): a total of 100
accepts 95-105 listings; small totals effectively require an exact match.

| Status | Meaning |
|---|---|
| `ok` | Inside the interval |
| `below_range` | Fewer listings than accepted (data missing, e.g. pagination stopped early) |
| `above_range` | More listings than accepted (duplicates or a changed search) |
| `limited` | Below range because `--limit` stopped the run on purpose (not a failure) |
| `unknown` | Total not found in the heading (likely a site change) |

If any search is `below_range`, `above_range` or `unknown`, nothing is
uploaded and the runner exits with an error, so the Airflow task fails.
`--allow-incomplete` overrides this.

### ALFA: 600-result site cap

Since December 2026 alfa.bo serves only pages 1-50 of a search (600
listings); every later page number returns page 50 again. The 2026-12-23 run
read the right number of rows but kept only 600 unique listings for each of
Departamento, Terreno, Casa and Local Comercial (2,819 of ~5,100), and still
passed because the check counted rows. That batch was moved to
`archive/alfa/20261223_111843_incomplete/` in the container.

The scraper now:

- splits any search that reports more than 600 listings, first by department
  (`departamento_id` 1-9) and then by halving the price range
  (`precio_min`/`precio_max`, starting at 100,000) until each piece fits.
  Price bounds are inclusive, so a listing priced exactly at a cut is read
  twice and kept once. Prices are compared as raw numbers in each listing's
  currency (Bs or USD);
- stops paginating when a page repeats the previous one;
- validates the unique listings found per property type against the total of
  the unfiltered type search, so repeated pages fail the check.

### Publishing: upload only when the check passes

`publish.py` applies the same rules to every runner:

1. **Before scraping:** the Azure settings are checked (credentials and
   container), and a `--limit` run without `--no-upload` is refused. A run that
   could not upload fails at once instead of after a long scrape.
2. **After scraping:** one file per city is written to a temporary folder.
3. **Check passes** (every search `ok`, i.e. within ±5%): the files are
   uploaded to `<container>/<source>/<timestamp>/`, logged as
   `event=blob_upload_success`, and the temporary folder is deleted.
4. **Check fails** (or no listings): nothing is uploaded
   (`event=blob_upload_skipped`), the temporary folder is deleted and the run
   exits non-zero.

Results are printed per search and in a run summary, and logged as
`event=<source>_completeness` lines (`c21`, `remax`, `alfa`, `firmacasas`) in `logs/processed_files.log` (`status`,
`expected`, `rows_read`, `duplicates`, `scraped` = unique listings kept,
`min_accepted`, `max_accepted`, `pages`, `url`).
Tests: `tests/test_c21_completeness.py`, `tests/test_remax_searches.py`,
`tests/test_alfa_parsing.py`, `tests/test_firmacasas_completeness.py`,
`tests/test_completeness_all_sources.py`, `tests/test_publish.py`.

Until 2026-12-13 pagination was capped at 10 pages (1,000 listings per
search), which dropped 605 Santa Cruz listings in the 2026-12-12 batch.

## Output

- Files: `<source>_house_listings_<city>_<YYYYMMDD_HHMMSS>.<parquet|json>`,
  one file per city. Parquet files are Snappy-compressed and typed (see
  [Parquet types](#parquet-types)). They are written to a temporary folder
  and deleted after the upload; nothing is stored in `data/` (since
  2026-12-14). `--output DIR` keeps a copy.
  The `house_listings` file name is historical: C21 and Firmacasas files also
  contain apartments, land, commercial properties and rentals.
- Run log: `<project root>/logs/processed_files.log` (one line per file,
  completeness results, RE/MAX pagination and Azure upload events). Blob URLs
  are logged without their query string, so a SAS token is never written.
- Azure Blob: `<container>/<source>/<batch>/<file>`, with sources `c21/`,
  `remax/`, `firmacasas/` and `alfa/`, plus `c21_details/`, `remax_details/`
  `firmacasas_details/` and `alfa_details/` for the listing details.
- `PROJECT_ROOT` env var overrides the root used for `logs/` (the Airflow DAG
  sets it to the container mount).

### Environment variables

| Variable | Used for |
|---|---|
| `AZURE_STORAGE_CONNECTION_STRING` | Upload auth (preferred; also creates the container if missing) |
| `AZURE_STORAGE_CONTAINER_SAS_URL` | Alternative auth: container SAS URL |
| `AZURE_STORAGE_ACCOUNT_URL` + `AZURE_STORAGE_SAS_TOKEN` | Alternative auth: account URL + SAS |
| `AZURE_STORAGE_CONTAINER` | Default container name |
| `PROJECT_ROOT` | Optional output root override |

## Listing details (C21, RE/MAX, Firmacasas, ALFA)

The detail runners process each listing **once**. They share their run
flow (`detail_runner.py`) and differ only in how a listing is read:

| Source | Runner | What it adds |
|---|---|---|
| Century 21 | `run_c21_details.py` | Coordinates, street, rooms, parking, construction year, agent-entered quality and condition, the amenity checklist, listing status (e.g. `cerrada`), photo URLs |
| RE/MAX | `run_remax_details.py` | Coordinates, city/province/zone, amenity list (from 112 options), listing status (e.g. `Oferta/Reserva`), listing and contract dates, prices in USD and BOB, photo URLs |
| Firmacasas | `run_firmacasas_details.py` | Coordinates, amenity list, parking, bedrooms with en-suite, construction year, created/approved/updated dates, presale and exclusivity, photo URLs |
| ALFA | `run_alfa_details.py` | Public listing reference/type/operation, price, address and location, property specifications, dates, amenities and photo URLs |

```bash
# Full run: needs the AZURE_* settings and the Snowflake CLI connection (default bolivia-real-estate-dev)
uv run --env-file .env pipelines/ingestion/bronze/run_remax_details.py
uv run --env-file .env pipelines/ingestion/bronze/run_alfa_details.py

# Local test: two listings, no Snowflake, no upload
uv run pipelines/ingestion/bronze/run_remax_details.py --no-upload --output /tmp/remax_details \
  --listing-url https://remax.bo/propiedad/<slug> --listing-url https://remax.bo/propiedad/<slug>

# ALFA details; same local-only options are available for testing
uv run pipelines/ingestion/bronze/run_alfa_details.py --no-upload --output /tmp/alfa_details \
  --listing-url https://alfa.bo/propiedades/<slug>
```

How "once" works:

1. **To-do list from Snowflake.** One query (role `REAL_ESTATE_DEV_INGESTOR`)
   returns every listing id in the source's Bronze listings table (any batch)
   with no row in its Bronze details table, one row per id (latest URL when
   it changed). For C21, listings that have left the site are included: C21
   still answers for most of them, with their final status.
2. **Fetch or capture.** C21, RE/MAX and Firmacasas use the pacing of
   their listing scrapers (0.15-0.6 s); a 404 is recorded as
   `fetch_status = 'not_found'`. ALFA fetches each public listing page with at
   least one second between requests (the runner checks robots.txt before its first
   listing request); HTTP 404 is recorded as `not_found`, while denied, blocked
   or unrecognized pages fail and remain retryable. Other
   errors are not recorded. The run stops after 20 consecutive failures
   (`--max-consecutive-errors`).
3. **Upload in parts** of 500 listings (`--part-size`) to
   `<container>/<source>_details/<batch>/<source>_listing_details_<batch>_partNNNN.parquet`.
   An interrupted run keeps the parts already uploaded.
4. **Load at the end.** The runner runs the source's COPY statement from
   `load_bronze_listings.sql`, so the next run's to-do list already skips
   these listings. With `--no-load`, or if the load fails, run
   `load_bronze_listings.sql` before the next detail run, or the same
   listings are fetched again. Silver keeps one row per listing even if a part
   is loaded twice.
5. **One run at a time per source.** `logs/<source>_details.lock` blocks a
   second run; delete it only if a run was killed and left it behind.

### Re-checking Century 21 listings that left

C21 keeps a listing's page after it leaves the search results, with its final
status. Run this after each scrape is loaded into Bronze:

```bash
uv run --env-file .env pipelines/ingestion/bronze/run_c21_details.py --recheck-gone
```

It fetches again the listings that are missing from the latest scrape and were
last seen without a final status (`cerrada` = closed deal, `expirada`,
`cancelada`), at most once per scrape. The new rows go to the same Bronze table;
the first ones stay. Silver keeps the original details in
`stg_c21__listing_details` and every status with its date in
`stg_c21__listing_status_checks`. Only C21 has this option: RE/MAX often deletes
the page, and ALFA and Firmacasas publish no deal status.

The first runs fetch every listing (C21 ~5,770, about 2.5 h; RE/MAX ~6,100;
Firmacasas ~740; ALFA ~5,250, about 2 h due to its one-second minimum
interval); later runs only the new ones.

| Option | Meaning |
|---|---|
| `--listing-url URL` | Fetch only this listing (repeatable); skips the Snowflake to-do query. |
| `--recheck-gone` | C21 only: re-check listings that left instead of fetching new ones. |
| `--limit N` | Fetch at most N listings. |
| `--part-size N` | Listings per uploaded file (default 500). |
| `--max-consecutive-errors N` | Stop after N failures in a row (default 20). |
| `--no-load` | Upload but do not load into Bronze. |
| `--snowflake-connection NAME` | Snowflake CLI connection (default `SNOWFLAKE_CONNECTION_NAME` or `bolivia-real-estate-dev`). |
| `--snowflake-role`, `--snowflake-warehouse` | Default `REAL_ESTATE_DEV_INGESTOR`, `COMPUTE_WH`. |
| `--output DIR`, `--no-upload`, `--azure-container` | As for the other runners. |

**Privacy.** Every detail scraper keeps only the fields it names (an
allow-list). Left out on purpose:

- C21: the agent's and office's names, phones and e-mails, and the free-text
  description. Street, number and coordinates are dropped when the listing
  hides them (`ocultarCalleInternet`, `ocultarNumeroInternet`,
  `ocultarMapaInternet`).
- RE/MAX: the agents (names, phones, e-mails, licence numbers, offices), the
  descriptions and the property-registration number. Coordinates are dropped
  when the listing hides its address (`show_addres_on_website`).
- Firmacasas: the owner and creator (names, phones, e-mails), the description,
  the comments and the property-registry number (`folio_number`), which can
  identify the owner.
- ALFA: descriptions, agents, offices and all contact information. Only
  allow-listed public property facts, amenity names and listing photo URLs are
  stored.

**Photos.** `PHOTO_URLS` is a JSON array of every listing photo in display
order and `PHOTO_COUNT` its length. Only the URLs are stored; they may stop
working once a listing is removed.

**ALFA authorization conditions.** ALFA has provided written authorization
for automated collection of public property listing data for statistical and
market analysis. The scraper waits at least one second between requests (ALFA reduced the
minimum from five seconds to one),
stores only an allow-list of property/listing facts, and does not store
descriptions, agent/office details or contact information. Do not redistribute
raw collected data or use it for direct commercial purposes. Attribute ALFA
when publishing statistics. Do not bypass access controls or automate
challenges; denied or unclear pages remain retryable.

## Parquet types

`parquet_export.py` builds each source's schema from its `Listing` dataclass,
so every file of a source has the same columns, order and types, even for a
city where a column is entirely empty:

| Python field type | Parquet type |
|---|---|
| `insert_datetime` | `timestamp[us, tz=UTC]` |
| `int` / `int \| None` | `int64` (nullable) |
| `float` / `float \| None` | `float64` (nullable) |
| `str` / `str \| None` | `string` (nullable) |

A value that does not fit its column type fails the write instead of
producing a mistyped file.

## Columns

Column order is stable per source; keep it that way.

| Column | C21 | RE/MAX | Firmacasas | Notes |
|---|:-:|:-:|:-:|---|
| `insert_datetime` | 1 | 1 | 1 | UTC ISO timestamp of capture |
| `city` | 2 | 2 | 2 | Slug, e.g. `la-paz`, `santa-cruz`, `santa-cruz-de-la-sierra` (naming differs per source). RE/MAX: the listing's own municipality from `location.city.name` (e.g. `cotoca`, `el-torno`), accents removed |
| `property_id` | 3 | 3 | 3 | Source listing id |
| `listing_id` | | | 4 | Numeric Firmacasas id |
| `property_type` | 4 | 4 | | C21: e.g. `Departamento en venta`; RE/MAX: `Casa` |
| `property_category` | | | 5 | e.g. `Casa`, `Departamento`, `Terreno` |
| `transaction_type` | | 5 | 6 | `Venta`, `Alquiler`, `Anticretico` (C21 encodes it in `property_type`) |
| `title` | 5 | 6 | 7 | |
| `location` | 6 | 7 | 8 | Free text |
| `address` | | 17 | 9 | RE/MAX: `location.first_address` (+ `second_address`), from batches of 2026-12-25 on |
| `land_m2` | 7 | 8 | 10 | Square metres |
| `construction_m2` | 8 | 9 | 11 | Square metres |
| `bedrooms` | 9 | 10 | 12 | |
| `bathrooms` | 10 | 11 | 13 | |
| `parking_spaces` | 11 | | 14 | |
| `price_text` | 12 | 12 | 15 | As displayed, e.g. `477.011 USD`, `USD 345000.00`, `consultar` |
| `price_amount` | 13 | 13 | 16 | Parsed number; empty when the price is "consultar" (on request) |
| `currency` | | | 17 | `USD` or `Bs.`; for C21/RE/MAX the currency is only in `price_text` (all USD so far) |
| `url` | 14 | 14 | 18 | Listing page |
| `thumbnail_url` | 15 | 15 | 19 | |
| `agency_name` | | 16 | | |
| `agent_name` | | | 20 | **Personal data** |
| `agent_phone` | | | 21 | **Personal data** |
| `zone` | | 18 | | RE/MAX: `location.zone.name`, e.g. `Villa Busch` |
| `province` | | 19 | | RE/MAX: `location.city.province.name` as given, e.g. `Cercado(Cb)` |
| `latitude` | | 20 | | RE/MAX: decimal degrees; empty when missing or 0 |
| `longitude` | | 21 | | RE/MAX: decimal degrees; empty when missing or 0 |

RE/MAX `address`, `zone`, `province`, `latitude` and `longitude` come from the
search page data with no extra requests; files before 2026-12-25 lack them.

C21 files do not contain the `map_google_url`, `map_latitude` and
`map_longitude` columns while map enrichment is disabled.

## Data notes

- Firmacasas rows include `agent_name` and `agent_phone` (personal data). Keep
  raw files out of git and restrict access in Snowflake.
- Every run is a full snapshot: the same listing appears again in each batch.
  Deduplicate downstream on `(source, property_id)` and `batch_timestamp`.
- Prices are mixed currency (USD and Bolivianos) across sources.
- Scraping depends on the sites' current HTML/API; a site redesign shows up as
  "No listings found" lines or a sharp drop in row counts.

### ALFA columns

ALFA files use their own order (read by position in `stg_alfa__listings`):

| # | Column | Notes |
|--:|---|---|
| 1 | `insert_datetime` | UTC ISO timestamp of capture |
| 2 | `city` | Department slug from the card location, e.g. `cochabamba`, `santa-cruz` |
| 3 | `property_id` | Listing slug from the URL (unique per listing) |
| 4 | `property_type` | Site type filter the listing was found under, e.g. `Departamento`, `Galpón o Industrial` |
| 5 | `transaction_type` | `Venta`, `Alquiler`, `Anticrético`, or several joined by ` / ` |
| 6 | `title` | |
| 7 | `location` | `Locality, Department` |
| 8 | `area_m2` | Single area shown on the card; land vs built area is not specified |
| 9 | `bedrooms` | |
| 10 | `bathrooms` | |
| 11 | `price_text` | As displayed, e.g. `Bs 95.000`, `$ 149,800`; sale-and-rent listings keep both: `Venta: Bs 5.250.000 \| Alquiler: Bs 25.000` |
| 12 | `price_amount` | First price shown, parsed (Bs uses `.` and $ uses `,` as thousands separator) |
| 13 | `currency` | `BOB` or `USD` |
| 14 | `url` | Listing page |
| 15 | `thumbnail_url` | Empty when the site shows its placeholder logo |

Card fields remain the default snapshot. Listing detail facts are fetched
separately on demand with `run_alfa_details.py`, under ALFA's written
authorization conditions described above.

### Crawling etiquette (ALFA)

alfa.bo's `robots.txt` allows `/propiedades/` for general crawlers, disallows
`/api/`, and blocks a list of bulk-scraping bots. The result scraper checks
`robots.txt` before each run (`assert_allowed_by_robots`) and waits 1-2 s
between requests. The detail runner checks it before its first listing-page
request and waits at least one second between page requests, as agreed with
ALFA's written authorization.

