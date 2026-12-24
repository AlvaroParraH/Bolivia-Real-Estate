-- Raw firmacasas snapshots, one row per listing per scrape batch (append-only).
-- Grain: (PROPERTY_ID, _BATCH_ID). Deduplicate downstream; nothing is updated in place.
CREATE TABLE IF NOT EXISTS BOLIVIA_REAL_ESTATE.BRONZE.RAW_FIRMACASAS_LISTINGS (
  INSERT_DATETIME     TIMESTAMP_TZ COMMENT 'Capture time of the scrape run (UTC)',
  CITY                VARCHAR COMMENT 'City or department slug as the source labels it (naming differs per source)',
  PROPERTY_ID         VARCHAR COMMENT 'Listing id at the source; with _BATCH_ID identifies a snapshot row',
  LISTING_ID          NUMBER COMMENT 'Numeric Firmacasas id',
  PROPERTY_CATEGORY   VARCHAR COMMENT 'e.g. Casa, Departamento, Terreno, Deposito',
  TRANSACTION_TYPE    VARCHAR COMMENT 'Venta, Alquiler or Anticretico',
  TITLE               VARCHAR COMMENT 'Listing title',
  LOCATION            VARCHAR COMMENT 'Free-text location',
  ADDRESS             VARCHAR COMMENT 'Street address',
  LAND_M2             FLOAT COMMENT 'Land area, square metres',
  CONSTRUCTION_M2     FLOAT COMMENT 'Built area, square metres',
  BEDROOMS            NUMBER COMMENT 'Bedrooms',
  BATHROOMS           NUMBER COMMENT 'Bathrooms',
  PARKING_SPACES      NUMBER COMMENT 'Parking spaces',
  PRICE_TEXT          VARCHAR COMMENT 'Price as displayed',
  PRICE_AMOUNT        FLOAT COMMENT 'Parsed price',
  CURRENCY            VARCHAR COMMENT 'USD or Bs.',
  URL                 VARCHAR COMMENT 'Listing page',
  THUMBNAIL_URL       VARCHAR COMMENT 'Thumbnail image',
  AGENT_NAME          VARCHAR COMMENT 'PERSONAL DATA: listing agent name',
  AGENT_PHONE         VARCHAR COMMENT 'PERSONAL DATA: listing agent phone',
  _SOURCE_FILE        VARCHAR COMMENT 'Stage-relative path of the loaded file (<source>/<batch>/<file>)',
  _FILE_ROW_NUMBER    NUMBER COMMENT 'Row number within the source file',
  _FILE_LAST_MODIFIED TIMESTAMP_NTZ COMMENT 'Last-modified time of the file in Azure Blob (UTC)',
  _BATCH_ID           VARCHAR COMMENT 'Scrape batch folder (YYYYMMDD_HHMMSS, local run time) taken from the file path',
  _LOADED_AT          TIMESTAMP_LTZ DEFAULT CURRENT_TIMESTAMP() COMMENT 'When the row was loaded into Snowflake'
)
COMMENT = 'Bronze: Firmacasas (firmacasas.com, public API) listings; contains PERSONAL DATA (AGENT_NAME, AGENT_PHONE). Loaded by COPY INTO from @BRONZE.STG_AZURE_LISTINGS/firmacasas/ (append-only full snapshots)';
