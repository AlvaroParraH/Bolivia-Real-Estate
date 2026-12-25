-- Raw remax snapshots, one row per listing per scrape batch (append-only).
-- Grain: (PROPERTY_ID, _BATCH_ID). Deduplicate downstream; nothing is updated in place.
CREATE TABLE IF NOT EXISTS BOLIVIA_REAL_ESTATE.BRONZE.RAW_REMAX_LISTINGS (
  INSERT_DATETIME     TIMESTAMP_TZ COMMENT 'Capture time of the scrape run (UTC)',
  CITY                VARCHAR COMMENT 'City or department slug as the source labels it (naming differs per source)',
  PROPERTY_ID         VARCHAR COMMENT 'Listing id at the source; with _BATCH_ID identifies a snapshot row',
  PROPERTY_TYPE       VARCHAR COMMENT 'Property type, e.g. ''Casa''',
  TRANSACTION_TYPE    VARCHAR COMMENT 'Venta, Alquiler or Anticretico',
  TITLE               VARCHAR COMMENT 'Listing title',
  LOCATION            VARCHAR COMMENT 'Zone and city',
  LAND_M2             NUMBER COMMENT 'Land area, square metres',
  CONSTRUCTION_M2     NUMBER COMMENT 'Built area, square metres',
  BEDROOMS            NUMBER COMMENT 'Bedrooms',
  BATHROOMS           NUMBER COMMENT 'Bathrooms',
  PRICE_TEXT          VARCHAR COMMENT 'Price as displayed (currency only here, so far always USD)',
  PRICE_AMOUNT        NUMBER COMMENT 'Parsed price; NULL when on request',
  URL                 VARCHAR COMMENT 'Listing page',
  THUMBNAIL_URL       VARCHAR COMMENT 'Thumbnail image',
  AGENCY_NAME         VARCHAR COMMENT 'RE/MAX office presenting the listing',
  ADDRESS             VARCHAR COMMENT 'Street address from location.first_address (+ second_address); NULL before batch 2026-12-25',
  ZONE                VARCHAR COMMENT 'Zone/neighbourhood from location.zone.name, e.g. ''Villa Busch''; NULL before batch 2026-12-25',
  PROVINCE            VARCHAR COMMENT 'Province from location.city.province.name, as given, e.g. ''Cercado(Cb)''; NULL before batch 2026-12-25',
  LATITUDE            FLOAT COMMENT 'Latitude in decimal degrees (WGS84) from location.latitude; NULL when missing or 0',
  LONGITUDE           FLOAT COMMENT 'Longitude in decimal degrees (WGS84) from location.longitude; NULL when missing or 0',
  _SOURCE_FILE        VARCHAR COMMENT 'Stage-relative path of the loaded file (<source>/<batch>/<file>)',
  _FILE_ROW_NUMBER    NUMBER COMMENT 'Row number within the source file',
  _FILE_LAST_MODIFIED TIMESTAMP_NTZ COMMENT 'Last-modified time of the file in Azure Blob (UTC)',
  _BATCH_ID           VARCHAR COMMENT 'Scrape batch folder (YYYYMMDD_HHMMSS, local run time) taken from the file path',
  _LOADED_AT          TIMESTAMP_LTZ DEFAULT CURRENT_TIMESTAMP() COMMENT 'When the row was loaded into Snowflake'
)
COMMENT = 'Bronze: RE/MAX (remax.bo) listings; CITY is the municipality slug from location.city.name. Loaded by COPY INTO from @BRONZE.STG_AZURE_LISTINGS/remax/ (append-only full snapshots)';

-- 2026-12-25: structured location columns added to an existing table (run as the table owner).
-- Rows loaded before this change keep NULL; the COPY maps missing Parquet fields to NULL.
ALTER TABLE BOLIVIA_REAL_ESTATE.BRONZE.RAW_REMAX_LISTINGS ADD COLUMN IF NOT EXISTS
  ADDRESS VARCHAR COMMENT 'Street address from location.first_address (+ second_address); NULL before batch 2026-12-25';
ALTER TABLE BOLIVIA_REAL_ESTATE.BRONZE.RAW_REMAX_LISTINGS ADD COLUMN IF NOT EXISTS
  ZONE VARCHAR COMMENT 'Zone/neighbourhood from location.zone.name, e.g. ''Villa Busch''; NULL before batch 2026-12-25';
ALTER TABLE BOLIVIA_REAL_ESTATE.BRONZE.RAW_REMAX_LISTINGS ADD COLUMN IF NOT EXISTS
  PROVINCE VARCHAR COMMENT 'Province from location.city.province.name, as given, e.g. ''Cercado(Cb)''; NULL before batch 2026-12-25';
ALTER TABLE BOLIVIA_REAL_ESTATE.BRONZE.RAW_REMAX_LISTINGS ADD COLUMN IF NOT EXISTS
  LATITUDE FLOAT COMMENT 'Latitude in decimal degrees (WGS84) from location.latitude; NULL when missing or 0';
ALTER TABLE BOLIVIA_REAL_ESTATE.BRONZE.RAW_REMAX_LISTINGS ADD COLUMN IF NOT EXISTS
  LONGITUDE FLOAT COMMENT 'Longitude in decimal degrees (WGS84) from location.longitude; NULL when missing or 0';
