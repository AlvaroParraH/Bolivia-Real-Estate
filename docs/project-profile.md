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
- dbt adapter/version, profile strategy, selected models, and deployment owner.
- Airflow runtime, provider versions, authentication, and release process.
- Testing, CI/CD approvals, rollback, and operational monitoring.

## Decisions and links

- 2026-12-12: ported scrapers, Airflow DAG and dbt staging models from the
  previous `Bolivia-Real-Estate-ETL` project into the `pipelines/` layout.
- Flow: scrapers -> CSV in `data/<batch>/` -> Azure Blob (`<source>/<batch>/`)
  -> Snowflake external stage -> dbt staging tables `stg_<source>__listings`.
- Connection settings come from the project-root `.env` (`.env.example` lists
  the names). dbt `profiles.yml` holds only `env_var()` references; targets
  `dev` (local) and `airflow` (containers).
- The external stage, file format and storage integration were created
  manually in the previous project and are not yet in
  `infra/snowflake/migrations/`.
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
  "N propiedades encontradas", staging model `stg_alfa__listings`. Reads only
  public result pages, checks robots.txt and waits 1-2 s between requests.
- 2026-12-14: Firmacasas no longer filters on categories 1-10 (missed
  category 11, Depósito, 6 of 723 listings) and now has the same +/-5%
  completeness check against the API `count`.

## Open issues

- Local `.env` Snowflake values must point at the real-estate database and a
  least-privilege dbt role (not an administrator role).
- External stage, CSV file format and Azure storage integration do not yet
  exist in the current Snowflake account and are not in `infra/snowflake/migrations/`.
- No masking policy on Firmacasas `agent_name` / `agent_phone`.
- C21 map columns are empty (detail-page enrichment disabled in the scraper).
- C21 searches cover 5 type/operation combinations in 8 departments; Pando,
  commercial property types and land for rent are not scraped.
- ALFA cards show one area without saying land or built; prices mix BOB and
  USD (see `currency`).
- Older staging models cast areas and prices with `try_to_number` without a
  scale, which rounds to whole numbers (e.g. 203.37 -> 203); `stg_alfa__listings` uses
  scale 2.
- No dbt tests, intermediate or Gold models; no schedule on
  the Airflow DAG (manual trigger only).
