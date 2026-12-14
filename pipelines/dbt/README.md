# dbt project

Project `bolivia_real_estate`, root `pipelines/dbt/`. dbt-core 1.11 with the
dbt-snowflake adapter (installed by `uv sync`), package `dbt_utils` 1.3.3.

## Models

`models/silver/staging/real_estate/` (materialized as tables, tag `real_estate`):

| Model | Source files |
|---|---|
| `stg_c21__listings` | `<stage>/c21/` |
| `stg_remax__listings` | `<stage>/remax/` |
| `stg_firmacasas__listings` | `<stage>/firmacasas/` (contains agent PII) |
| `stg_alfa__listings` | `<stage>/alfa/` |

Each model reads every CSV under its folder directly from the external stage,
casting columns by position. Column meanings are in
`models/silver/staging/real_estate/_models.yml`; the file layout is in
`pipelines/ingestion/bronze/README.md`. Models are rebuilt in full on every
run and include all batches, so a listing appears once per scrape batch.

No intermediate or Gold models exist yet.

## Required Snowflake objects (not managed by dbt)

These must exist in the target account before `dbt run`. They were created
by hand in the previous project and are **not yet defined** in
`infra/snowflake/migrations/bronze/`:

| Object | Default name (override) | Requirements |
|---|---|---|
| Storage integration | (not referenced by dbt) | Azure tenant + allowed location of the scraper container |
| External stage | `@BOLIVIA_REAL_ESTATE.STAGE.BOLIVIA_REAL_ESTATE_STAGE` (`DBT_SCRAPER_STAGE`) | Points at the Azure container root that holds `c21/`, `remax/`, `firmacasas/` |
| CSV file format | `BOLIVIA_REAL_ESTATE.STAGE.SCRAPER_CSV_FF` (`DBT_SCRAPER_FILE_FORMAT`) | `TYPE = CSV`, `SKIP_HEADER = 1`, `FIELD_OPTIONALLY_ENCLOSED_BY = '"'`, UTF-8 (files have a BOM) |

The dbt role needs `USAGE` on the stage and file format (and their database
and schema), plus `CREATE TABLE` in the target schema.

## Profile

`profiles.yml` is committed and contains only `env_var()` references:

| Target | Selected by | Variables |
|---|---|---|
| `dev` (default) | local runs | `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE`, `SNOWFLAKE_SCHEMA`, `SNOWFLAKE_AUTHENTICATOR`, `DBT_SNOWFLAKE_USER`, `DBT_SNOWFLAKE_PASSWORD` |
| `airflow` | `DBT_TARGET=airflow` (set by the DAG) | `AIRFLOW_SNOWFLAKE_*` equivalents |

Queries are tagged `bolivia_real_estate_dbt_dev` / `bolivia_real_estate_dbt_airflow`
for cost attribution. `SNOWFLAKE_AUTHENTICATOR` defaults to `snowflake`
(user + password).

## Commands (from the project root)

```bash
uv run --env-file .env dbt deps  --project-dir pipelines/dbt --profiles-dir pipelines/dbt
uv run --env-file .env dbt debug --project-dir pipelines/dbt --profiles-dir pipelines/dbt
uv run --env-file .env dbt run   --project-dir pipelines/dbt --profiles-dir pipelines/dbt --select tag:real_estate
uv run --env-file .env dbt docs generate --project-dir pipelines/dbt --profiles-dir pipelines/dbt
```

`dbt run` creates or replaces tables in Snowflake.

## Troubleshooting

- `Role '...' is not granted to this user` in `dbt debug`: `SNOWFLAKE_ROLE`
  in `.env` is not granted to `DBT_SNOWFLAKE_USER`; use a role that user has.
- `Stage ... does not exist or not authorized`: create the required objects
  above or point `DBT_SCRAPER_STAGE` / `DBT_SCRAPER_FILE_FORMAT` at existing ones.
- Generated files (`target/`, `logs/`, `dbt_packages/`, `.user.yml`) are
  git-ignored; `package-lock.yml` is committed.
