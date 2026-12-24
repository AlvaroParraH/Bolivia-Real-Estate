-- Raw alfa snapshots, one row per listing per scrape batch (append-only).
-- Grain: (PROPERTY_ID, _BATCH_ID). Deduplicate downstream; nothing is updated in place.
CREATE TABLE IF NOT EXISTS BOLIVIA_REAL_ESTATE.BRONZE.RAW_ALFA_LISTINGS (
  INSERT_DATETIME     TIMESTAMP_TZ COMMENT 'Capture time of the scrape run (UTC)',
  CITY                VARCHAR COMMENT 'City or department slug as the source labels it (naming differs per source)',
  PROPERTY_ID         VARCHAR COMMENT 'Listing id at the source; with _BATCH_ID identifies a snapshot row',
  PROPERTY_TYPE       VARCHAR COMMENT 'Site type filter the listing was found under',
  TRANSACTION_TYPE    VARCHAR COMMENT 'Venta, Alquiler, Anticretico, or several joined by '' / ''',
  TITLE               VARCHAR COMMENT 'Listing title',
  LOCATION            VARCHAR COMMENT '''Locality, Department''',
  AREA_M2             FLOAT COMMENT 'Single area on the card; land vs built not specified',
  BEDROOMS            NUMBER COMMENT 'Bedrooms',
  BATHROOMS           NUMBER COMMENT 'Bathrooms',
  PRICE_TEXT          VARCHAR COMMENT 'Price(s) as displayed; sale-and-rent listings keep both',
  PRICE_AMOUNT        FLOAT COMMENT 'First price shown, parsed',
  CURRENCY            VARCHAR COMMENT 'BOB or USD',
  URL                 VARCHAR COMMENT 'Listing page',
  THUMBNAIL_URL       VARCHAR COMMENT 'Thumbnail image; NULL for the site placeholder',
  _SOURCE_FILE        VARCHAR COMMENT 'Stage-relative path of the loaded file (<source>/<batch>/<file>)',
  _FILE_ROW_NUMBER    NUMBER COMMENT 'Row number within the source file',
  _FILE_LAST_MODIFIED TIMESTAMP_NTZ COMMENT 'Last-modified time of the file in Azure Blob (UTC)',
  _BATCH_ID           VARCHAR COMMENT 'Scrape batch folder (YYYYMMDD_HHMMSS, local run time) taken from the file path',
  _LOADED_AT          TIMESTAMP_LTZ DEFAULT CURRENT_TIMESTAMP() COMMENT 'When the row was loaded into Snowflake'
)
COMMENT = 'Bronze: ALFA Inmobiliaria (alfa.bo) listings; CITY is the department slug. Loaded by COPY INTO from @BRONZE.STG_AZURE_LISTINGS/alfa/ (append-only full snapshots)';
