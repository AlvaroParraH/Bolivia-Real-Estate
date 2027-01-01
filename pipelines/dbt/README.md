# dbt project (Silver and Gold)

Transforms the Bronze scraper tables in `BOLIVIA_REAL_ESTATE.BRONZE` into Silver
(`SILVER`) and Gold (`GOLD`) models. It runs as a **dbt Project on Snowflake**:
the project is uploaded to Snowflake and executed there, so no credentials are
stored and nothing runs on a local warehouse connection.

| Item | Value |
|---|---|
| dbt version | 2.0.0 (dbt Fusion engine) on the project object; locally dbt Core 1.12.3 checks the project with the 2.0 parser |
| Project object | `BOLIVIA_REAL_ESTATE.SILVER.BOLIVIA_REAL_ESTATE_DBT` |
| Role | `REAL_ESTATE_DEV_TRANSFORMER` ([grants](../../infra/snowflake/governance/real_estate_dev_transformer.sql)) |
| Warehouse | `COMPUTE_WH` |
| Packages | none (packages would need an external access integration) |

## Layout

| Path | Contents |
|---|---|
| `models/silver/staging/` | `stg_<source>__listings` for c21, remax, alfa and firmacasas: one cleaned view per Bronze table, grain listing x batch, same columns |
| `models/silver/staging/stg_c21__listing_details.sql` | C21 listing details (coordinates, rooms, parking, amenities, photo URLs), one row per listing; joins `stg_c21__listings` on `listing_id` |
| `models/silver/staging/stg_c21__listing_status_checks.sql` | Every check of a C21 listing page and the status it showed; `is_current_status` marks the one `int_listing_lifecycle` uses |
| `models/silver/staging/stg_remax__listing_details.sql` | RE/MAX listing details (coordinates, status, dates, amenity flags, photo URLs), one row per listing; joins `stg_remax__listings` on `listing_id` |
| `models/silver/staging/stg_firmacasas__listing_details.sql` | Firmacasas listing details (coordinates, parking, year built, dates, amenity flags, photo URLs), one row per listing; joins `stg_firmacasas__listings` on `listing_id` |
| `models/silver/staging/stg_alfa__listing_details.sql` | ALFA listing details (allow-listed facts, prices, location, specifications, amenities and photo URLs), one row per listing; joins `stg_alfa__listings` on `listing_id` |
| `models/silver/intermediate/int_listing_details__unified.sql` | The detail pages of all four agencies in one shape, one row per listing: rooms, sizes, floor, year built, condition, location, shared amenity flags and photos (NULL where an agency does not publish a field) |
| `models/silver/intermediate/int_osm_zone_market_names.sql` | Review list: each OpenStreetMap zone with listings, the zone label agents use for it (majority vote) and the market zone name it gives listings without a label; fix wrong ones in `seeds/zone_name_overrides.csv` |
| `models/silver/intermediate/int_listing_zone.sql` | Municipality, district and zone of every listing from its coordinates: the OpenStreetMap municipality and district outlines it lies in and the nearest zone centre (within 2 km), a market zone name agents use (own label, else the agents' majority label for that OSM zone), next to the agency's own zone name; listings without coordinates keep their row (table) |
| `models/silver/intermediate/int_listing_lifecycle.sql` | One row per listing per agency across every scrape: first and last seen, price changes, latest attributes and a lifecycle status (active, under offer, sold or rented confirmed by the agency, withdrawn, missing once when it is absent from the latest scrape only, or removed when it is absent from two scrapes in a row; removed is an upper bound for sales) |
| `models/silver/intermediate/int_listing_property.sql` | The likely home of each listing (table): repeats at another agency (`cross_agency`) or published again by the same one (`repost`), with a confidence, and `is_in_development` for near-identical units nearby. Thresholds are at the top of the file |
| `models/gold/marts/` | Consumer tables, readable by the MCP server role. Tagged `gold`: `build --select tag:gold` |
| `models/gold/marts/dim_listing.sql` | One row per listing: type, sizes, rooms, amenities, coordinates and `is_location_reliable` |
| `models/gold/marts/dim_property.sql` | One row per likely home: its listings, agencies, dates and current price range |
| `models/gold/marts/dim_zone.sql` | One row per zone within a municipality, plus one per municipality for listings with no zone |
| `models/gold/marts/fct_listing_lifecycle.sql` | One row per listing: dates on the market, asking-price changes and status |
| `models/gold/marts/fct_listing_history.sql` | One row per listing per scrape, even when nothing changed: asking price on each date, change since the previous one and whether the listing is new |
| `models/gold/marts/mart_apartment_comparables.sql` | Apartments for sale now with a usable price per m², next to their zone and municipality medians; `zone_typical_usd_per_m2` counts each home once and leaves developments out. The home being priced is never stored here or in the repo (it is public): compare it at query time |
| `models/gold/marts/mart_zone_prices.sql` | Current asking prices by zone, property type, operation and size band (plus an `all` band): middle half, median and number of homes, each home once and developments left out |
| `macros/generate_schema_name.sql` | Builds in `SILVER`/`GOLD` exactly, not `SILVER_GOLD` |
| `macros/normalize_department.sql` | Department slug or label to official name |
| `macros/listings.sql` | Shared listings logic: place key, operation, USD price, plausibility flag, price per m², checklist yes/no flag |
| `macros/zones.sql` | Zone names: `zone_key` (comparison form, without accents or a leading "Zona"/"Barrio") and `zone_display_name`; `zone_dimension_key` builds the key of `dim_zone` |
| `seeds/place_departments.csv` | Municipality/city to department (RE/MAX, Firmacasas), loaded as `SILVER.PLACE_DEPARTMENTS` |
| `seeds/osm_zones.csv`, `seeds/osm_districts.csv`, `seeds/osm_municipalities.csv` | Named zones (centre points), district outlines and simplified municipality outlines for Bolivia from OpenStreetMap, each with its municipality and department (© OpenStreetMap contributors, ODbL), generated by `pipelines/ingestion/reference/fetch_osm_zones.py`; loaded as `SILVER.OSM_ZONES`, `SILVER.OSM_DISTRICTS` and `SILVER.OSM_MUNICIPALITIES` |
| `seeds/zone_name_overrides.csv` | Hand-maintained market zone name for an OpenStreetMap zone where the agents' vote is wrong or thin |

Models set their schema with `+schema` in `dbt_project.yml`. Descriptions in the
`.yml` files become Snowflake comments (`persist_docs`).

## Commands (from the repository root)

Local check with the dbt 2.0 parser, no connection (dbt Core 1.12 is a dev dependency;
`--use-v2-parser` applies the stricter 2.0 rules: unknown YAML keys, configs,
macros and vars fail):

```bash
uv run dbt parse --use-v2-parser --project-dir pipelines/dbt --profiles-dir pipelines/dbt
```

`dbt compile`/`build` need a connection: run them in Snowflake, which compiles
the project with dbt 2.0.0 on each deploy.

Lint the SQL with SQLFluff (Snowflake dialect, Jinja templater with dbt builtins and
this project's macros; settings in `.sqlfluff`). It runs offline, so it checks style and
syntax but not whether Snowflake accepts the compiled SQL:

```bash
uv run sqlfluff lint pipelines/dbt/models pipelines/dbt/macros
```

Deploy and run in Snowflake (Snowflake CLI, connection `bolivia-real-estate-dev`):

```bash
snow dbt deploy BOLIVIA_REAL_ESTATE_DBT --source pipelines/dbt --profiles-dir pipelines/dbt \
  --dbt-version 2.0.0 --exclude-gitignore --database BOLIVIA_REAL_ESTATE --schema SILVER \
  --role REAL_ESTATE_DEV_TRANSFORMER --warehouse COMPUTE_WH -c bolivia-real-estate-dev

# Connection options go before the project name: everything after the dbt command is passed to dbt.
snow dbt execute -c bolivia-real-estate-dev --database BOLIVIA_REAL_ESTATE --schema SILVER \
  --role REAL_ESTATE_DEV_TRANSFORMER --warehouse COMPUTE_WH \
  BOLIVIA_REAL_ESTATE_DBT build --select stg_c21__listings
```

The same from SQL (Snowsight worksheet, or a task):
`EXECUTE DBT PROJECT BOLIVIA_REAL_ESTATE.SILVER.BOLIVIA_REAL_ESTATE_DBT ARGS = 'build --select stg_c21__listings';`

`--exclude-gitignore` reads `pipelines/dbt/.gitignore` and keeps local `target/` and `logs/` out of the upload.
Each deploy adds a version of the project object. To go back to dbt Core:
`ALTER DBT PROJECT BOLIVIA_REAL_ESTATE.SILVER.BOLIVIA_REAL_ESTATE_DBT SET DBT_VERSION = '1.12.3';`.

Do not use `--force`: it replaces the object and drops its run history.

Merging to `main` does not change Snowflake: deploy after a merge so both run the same code.

## Seeds

`build` without a selector also loads the seeds. After editing one seed, load it and
rebuild what depends on it, e.g. `build --select zone_name_overrides+`.

If a seed's **columns** change, the existing table keeps the old ones and the load
fails. That seed then needs a dbt full refresh, which drops the table and reloads it
from the CSV; limit it to that seed.

To correct a zone name, check `int_osm_zone_market_names` (low vote share, or no
accepted name), then add a row to `seeds/zone_name_overrides.csv` with the
OpenStreetMap id, the name and a note. An agency's own zone label still wins.
