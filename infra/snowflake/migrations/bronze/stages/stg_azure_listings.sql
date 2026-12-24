-- External stage over the scraper container. Layout: <source>/<batch YYYYMMDD_HHMMSS>/<file>.parquet
-- Uses the existing storage integration AZURE_BOLIVIA_REAL_ESTATE (no secret stored in Snowflake).
CREATE STAGE IF NOT EXISTS BOLIVIA_REAL_ESTATE.BRONZE.STG_AZURE_LISTINGS
  URL = 'azure://blobprojects.blob.core.windows.net/bolivia-real-estate/'
  STORAGE_INTEGRATION = AZURE_BOLIVIA_REAL_ESTATE
  FILE_FORMAT = BOLIVIA_REAL_ESTATE.BRONZE.FF_PARQUET
  COMMENT = 'Azure Blob container bolivia-real-estate: scraper Parquet snapshots per source and batch';
