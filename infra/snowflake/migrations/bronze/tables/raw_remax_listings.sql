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
  _SOURCE_FILE        VARCHAR COMMENT 'Stage-relative path of the loaded file (<source>/<batch>/<file>)',
  _FILE_ROW_NUMBER    NUMBER COMMENT 'Row number within the source file',
  _FILE_LAST_MODIFIED TIMESTAMP_NTZ COMMENT 'Last-modified time of the file in Azure Blob (UTC)',
  _BATCH_ID           VARCHAR COMMENT 'Scrape batch folder (YYYYMMDD_HHMMSS, local run time) taken from the file path',
  _LOADED_AT          TIMESTAMP_LTZ DEFAULT CURRENT_TIMESTAMP() COMMENT 'When the row was loaded into Snowflake'
)
COMMENT = 'Bronze: RE/MAX (remax.bo) listings; CITY is the municipality slug from location.city.name. Loaded by COPY INTO from @BRONZE.STG_AZURE_LISTINGS/remax/ (append-only full snapshots)';
