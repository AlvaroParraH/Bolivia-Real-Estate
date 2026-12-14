# Snowflake migrations

Organize reviewed non-dbt object changes under `bronze/`, `silver/`, and
`gold/`. Each layer contains `dynamic_tables/`, `file_formats/`, `functions/`,
`pipelines/`, `policies/`, `procedures/`, `stages/`, `storage_integrations/`,
`streamlits/`, `tables/`, and `views/`.

These are source-code responsibilities, not database/schema names or execution
order. Use only the areas needed by the project. Account-scoped or shared
objects, including storage integrations, must have one agreed owner/location;
do not create a copy per layer merely because the folders exist.

Keep dbt-managed tables, views, and dynamic tables in `pipelines/dbt/`; do not
manage the same object with both dbt and migrations. This `pipelines/` folder
holds approved Snowflake-native pipeline definitions, not Python ingestion or
Airflow DAGs; those remain under the project's root `pipelines/` tree.

Choose the project's migration runner, file naming/versioning, dependency
order, target environment, approvals, and rollback before adding executable
SQL. No migration runner, SQL files, deployment, or account access is created
or performed by initialization. Never store credentials here.

## Objects this project still needs

The dbt staging models depend on objects that are not defined here yet (see
`pipelines/dbt/README.md` for required settings):

- `bronze/storage_integrations/`: Azure storage integration for the scraper container.
- `bronze/stages/`: external stage over that container (`c21/`, `remax/`, `firmacasas/`, `alfa/`).
- `bronze/file_formats/`: CSV file format for the scraper files.
