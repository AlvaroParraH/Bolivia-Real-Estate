{#-
    Location of the scraper CSV files that Airflow uploads to Azure Blob Storage.
    Both values come from environment variables (see .env.example) so no
    account-specific names are hard-coded. Defaults match the previous project.
-#}

{% macro scraper_stage_path(source_name) -%}
    {{ env_var('DBT_SCRAPER_STAGE', '@BOLIVIA_REAL_ESTATE.STAGE.BOLIVIA_REAL_ESTATE_STAGE') }}/{{ source_name }}/
{%- endmacro %}

{% macro scraper_file_format() -%}
    {{ env_var('DBT_SCRAPER_FILE_FORMAT', 'BOLIVIA_REAL_ESTATE.STAGE.SCRAPER_CSV_FF') }}
{%- endmacro %}
