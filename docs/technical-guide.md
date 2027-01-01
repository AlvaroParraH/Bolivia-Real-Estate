# Technical guide

Everything needed to set up, run and find your way around the project. For what
the project is and why it exists, see the [main README](../README.md).

## Project context

| | |
|---|---|
| Domain | Real estate (Bolivia) |
| Owner | Personal project |
| Data sensitivity | Contains personal data at the source (agent names/phones); scrapers drop it except Firmacasas `AGENT_NAME`/`AGENT_PHONE` in Bronze |
| Consumers | Personal analysis |
| Environment | dev |
| Sources | C21, RE/MAX and ALFA (web scraping), Firmacasas (public API); ALFA details are automatically extracted from public listing pages under written authorization. Zone, district and municipality reference data from OpenStreetMap (ODbL) |

Decisions and open issues: [project-profile.md](project-profile.md).

## Architecture

```text
C21 / RE/MAX (Playwright)  ┐
ALFA (HTTP, HTML)          ┤
Firmacasas (public API)    ┤
Listing details (C21, RE/MAX, Firmacasas, ALFA) ┴─> Parquet ─> Azure Blob <source>/<batch>/
                                               │
                                     COPY INTO │ (REAL_ESTATE_DEV_INGESTOR)
                                               ▼
                       Snowflake BOLIVIA_REAL_ESTATE.BRONZE.RAW_*  (append-only, as scraped)
                                               │
                                dbt Project on │ Snowflake (REAL_ESTATE_DEV_TRANSFORMER)
                                               ▼
                       SILVER stg_<source>__listings, stg_<source>__listing_details  (cleaned views)
                                               │
OpenStreetMap ─> dbt seeds osm_* ─────────────>┤
                                               ▼
                       SILVER int_listing_lifecycle, int_listing_details__unified,
                              int_listing_zone  (all agencies, one row per listing),
                              int_listing_property  (listings that are likely the same home),
                              int_osm_zone_market_names  (one row per zone, for review)
                                               ▼
                       GOLD dim_listing, dim_property, dim_zone, fct_listing_lifecycle, fct_listing_history,
                              mart_apartment_comparables, mart_zone_prices  (tables)
                       planned: monthly market movement
```

- Listing scrapers check completeness (±5% of the total the site reports) and
  upload only when it passes.
- The detail runners fetch each listing **once** (C21 listings that leave are
  checked again with `--recheck-gone`): the to-do list is the listing
  ids in Bronze without a details row, and each run loads its own files into
  Bronze when it finishes. ALFA detail requests are spaced by at least one
  second and collect only allow-listed public property facts; see the
  authorization conditions in the [Bronze guide](../pipelines/ingestion/bronze/README.md#listing-details-c21-remax-firmacasas-alfa).
- A listing counts as removed only after it is missing from two scrapes in a
  row; `removed_sale` and `removed_rental` are upper bounds for deals, not
  confirmed ones. Statuses published by C21 and RE/MAX take precedence.
- `int_listing_zone` places each listing by its coordinates. `market_zone_name`
  is, in order: the agency's own zone label, a manual override, the label most
  agents use for that OpenStreetMap zone, the OpenStreetMap name, or a broad
  agency label such as "Sur".
- `int_listing_property` joins listings of one home only when each is the
  other's single candidate, so it misses some repeats rather than merging
  different homes. Near-identical units of a development are flagged
  (`is_in_development`), not merged. `mart_zone_prices` and the `typical`
  columns of `mart_apartment_comparables` count each home once and leave
  developments out; other medians do not.
- OpenStreetMap data is © OpenStreetMap contributors under the ODbL: credit it
  when publishing results, and share any published derived database under the
  same licence.
- Sources: https://c21.com.bo, https://remax.bo, https://firmacasas.com, https://alfa.bo.

## Repository layout

| Path | Contents |
|---|---|
| `pipelines/ingestion/bronze/` | Scrapers and runners ([README](../pipelines/ingestion/bronze/README.md)) |
| `pipelines/ingestion/reference/` | `fetch_osm_zones.py`: refreshes the OpenStreetMap seeds |
| `pipelines/dbt/` | dbt project for Silver and Gold, run as a dbt Project on Snowflake ([README](../pipelines/dbt/README.md)) |
| `pipelines/orchestration/run_weekly.py` | The weekly update: every step in order ([how to run it](#weekly-update-everything-in-order)) |
| `pipelines/orchestration/airflow/` | Local Airflow (Docker) and the pipeline DAG ([README](../pipelines/orchestration/airflow/README.md)) |
| `infra/snowflake/governance/` | Roles, grants and setup SQL (ingestor, transformer, MCP server) |
| `infra/snowflake/migrations/` | Snowflake objects by layer and type ([README](../infra/snowflake/migrations/README.md)) |
| `tests/` | Python unit tests ([README](../tests/README.md)) |
| `docs/` | This guide and the project profile |
| `logs/` | Run log (git-ignored). Scraped files are not stored locally; they go to Azure Blob |
| `pyproject.toml`, `uv.lock` | Python dependencies (managed with uv) |
| `.env.example` | Names of all environment variables; copy to `.env` |

## Prerequisites

- Python 3.11+ (the project `.venv` uses 3.12) and [uv](https://docs.astral.sh/uv/)
- An Azure Storage container, for uploads
- Snowflake CLI (`snow`) with a named connection, for loads, dbt deploys and the detail runners
- Docker, for the local Airflow stack (optional)

## Setup

```bash
cp .env.example .env          # then fill in values (never commit .env)
uv sync                       # install Python dependencies into .venv
uv run playwright install chromium
```

Azure and Airflow settings are read from `.env`. Load it per command with
`uv run --env-file .env ...` rather than exporting it globally.

Do **not** put generic `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_PASSWORD`,
`SNOWFLAKE_AUTHENTICATOR`, `SNOWFLAKE_ROLE`, … variables in `.env` or your
shell: the Snowflake CLI applies them on top of every connection, which forces
password + MFA on each command. Use a named CLI connection (browser sign-in,
token cached in the OS keychain) instead.

## Run

### Weekly update (everything in order)

```bash
caffeinate -i uv run --env-file .env pipelines/orchestration/run_weekly.py
```

Runs these steps and stops at the first one that fails:

1. `scrape_c21`, `scrape_remax`, `scrape_firmacasas`, `scrape_alfa`
2. `load_bronze`
3. `details_c21`, `details_remax`, `details_firmacasas`, `details_alfa` (new listings only)
4. `recheck_c21` (how the C21 listings that left ended)
5. `dbt_build` (Silver and Gold, with their tests)

It first checks the Azure settings and the Snowflake sign-in, so it does not fail
halfway for lack of a login. `caffeinate -i` keeps a Mac awake meanwhile.

If a step fails, fix it and continue with `--from STEP`, as the message says. Do
not start again from the top: that scrapes the same week twice, and a listing
counts as removed once it is missing from two scrapes. `--skip STEP` leaves a step
out, for example an agency whose site is down, and `--dry-run` only shows the
commands. The output is kept in `logs/weekly_run_<time>.log`.

It does not deploy dbt: it builds the version last deployed to Snowflake.

The sections below run each part by hand.

### Scrapers

```bash
# Scrape, check completeness (±5%), upload to Azure Blob only if it passes.
# Local test without upload: add --limit 25 --no-upload --output /tmp/test
uv run --env-file .env pipelines/ingestion/bronze/run_c21.py
uv run --env-file .env pipelines/ingestion/bronze/run_remax.py
uv run --env-file .env pipelines/ingestion/bronze/run_firmacasas.py
uv run --env-file .env pipelines/ingestion/bronze/run_alfa.py

# Listing details, once per new listing (needs Snowflake for the to-do list and the load)
uv run --env-file .env pipelines/ingestion/bronze/run_c21_details.py
uv run --env-file .env pipelines/ingestion/bronze/run_remax_details.py
uv run --env-file .env pipelines/ingestion/bronze/run_firmacasas_details.py
uv run --env-file .env pipelines/ingestion/bronze/run_alfa_details.py

# After each scrape: how the C21 listings that left ended (sold, expired, cancelled)
uv run --env-file .env pipelines/ingestion/bronze/run_c21_details.py --recheck-gone
```

Options, output layout and data notes: [Bronze README](../pipelines/ingestion/bronze/README.md).

### Load into Bronze

```bash
snow sql -c <connection> --role REAL_ESTATE_DEV_INGESTOR \
  -f infra/snowflake/migrations/bronze/pipelines/load_bronze_listings.sql
```

Idempotent: files already loaded are skipped.

### Refresh the OpenStreetMap zones (only when fresher maps are wanted)

```bash
uv run python pipelines/ingestion/reference/fetch_osm_zones.py
```

Rewrites `osm_zones.csv`, `osm_districts.csv` and `osm_municipalities.csv` in
`pipelines/dbt/seeds/` with three Overpass API requests. Review the diff, then
deploy and build.

### Build Silver (dbt on Snowflake)

Deploy and build commands are in the [dbt README](../pipelines/dbt/README.md).
Merging a PR does not update Snowflake: the project there changes only when
`snow dbt deploy` runs.
Local checks without a connection:

```bash
uv run dbt parse --use-v2-parser --project-dir pipelines/dbt --profiles-dir pipelines/dbt
uv run sqlfluff lint pipelines/dbt/models pipelines/dbt/macros
```

### Tests

```bash
uv run python -m unittest discover -s tests
```

### Airflow

See [pipelines/orchestration/airflow/README.md](../pipelines/orchestration/airflow/README.md).

## Status

| Area | State |
|---|---|
| Scrapers | Working; three full scrapes so far (2026-12-14, 2026-12-23 and 2026-12-29) |
| Listing details | Loaded for all four agencies (first full runs 2026-12-26 and 2026-12-27, new listings added 2026-12-29) |
| Bronze | Loaded by COPY INTO from Azure Blob |
| Silver staging | Listings and listing details for all four agencies |
| Silver intermediate | Listing lifecycle, unified details, likely same homes, zones and market zone names, built in Snowflake |
| Gold | `dim_listing`, `dim_property`, `dim_zone`, `fct_listing_lifecycle`, `fct_listing_history`, `mart_apartment_comparables` and `mart_zone_prices` built. Planned: `dim_agency`, `dim_date` and `mart_market_monthly`, once there are more scrapes |
| Airflow | Runs the four listing scrapers only (no detail runs, Bronze load or dbt). Ported, not yet started in this project (set `AIRFLOW_UID` in `.env`) |
| Tests | Python unit tests for scrapers, completeness checks and the listing-detail workflows |
