-- Parquet file format for the scraper snapshots in Azure Blob.
-- Files are typed by the scrapers (see pipelines/ingestion/bronze/parquet_export.py).
CREATE FILE FORMAT IF NOT EXISTS BOLIVIA_REAL_ESTATE.BRONZE.FF_PARQUET
  TYPE = PARQUET
  USE_LOGICAL_TYPE = TRUE
  BINARY_AS_TEXT = FALSE
  COMMENT = 'Parquet snapshots written by the real-estate scrapers (Snappy, typed columns, timestamps in UTC)';
