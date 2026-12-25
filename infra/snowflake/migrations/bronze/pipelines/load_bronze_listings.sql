-- Load every new scraper file from Azure Blob into the Bronze tables.
-- Idempotent: Snowflake load metadata skips files already loaded (64 days),
-- and every batch has its own timestamped folder. Run as REAL_ESTATE_DEV_INGESTOR.
-- ON_ERROR = ABORT_STATEMENT: a malformed file fails the load instead of loading partially.
USE WAREHOUSE COMPUTE_WH;

COPY INTO BOLIVIA_REAL_ESTATE.BRONZE.RAW_C21_LISTINGS (
  INSERT_DATETIME,
  CITY,
  PROPERTY_ID,
  PROPERTY_TYPE,
  TITLE,
  LOCATION,
  LAND_M2,
  CONSTRUCTION_M2,
  BEDROOMS,
  BATHROOMS,
  PARKING_SPACES,
  PRICE_TEXT,
  PRICE_AMOUNT,
  URL,
  THUMBNAIL_URL,
  _SOURCE_FILE,
  _FILE_ROW_NUMBER,
  _FILE_LAST_MODIFIED,
  _BATCH_ID
)
FROM (
  SELECT
    $1:insert_datetime::TIMESTAMP_TZ,
    $1:city::VARCHAR,
    $1:property_id::VARCHAR,
    $1:property_type::VARCHAR,
    $1:title::VARCHAR,
    $1:location::VARCHAR,
    $1:land_m2::NUMBER,
    $1:construction_m2::NUMBER,
    $1:bedrooms::NUMBER,
    $1:bathrooms::NUMBER,
    $1:parking_spaces::NUMBER,
    $1:price_text::VARCHAR,
    $1:price_amount::NUMBER,
    $1:url::VARCHAR,
    $1:thumbnail_url::VARCHAR,
    METADATA$FILENAME,
    METADATA$FILE_ROW_NUMBER,
    METADATA$FILE_LAST_MODIFIED,
    SPLIT_PART(METADATA$FILENAME, '/', 2)
  FROM @BOLIVIA_REAL_ESTATE.BRONZE.STG_AZURE_LISTINGS/c21/
)
PATTERN = '.*[.]parquet'
FILE_FORMAT = (FORMAT_NAME = 'BOLIVIA_REAL_ESTATE.BRONZE.FF_PARQUET')
ON_ERROR = ABORT_STATEMENT;

COPY INTO BOLIVIA_REAL_ESTATE.BRONZE.RAW_REMAX_LISTINGS (
  INSERT_DATETIME,
  CITY,
  PROPERTY_ID,
  PROPERTY_TYPE,
  TRANSACTION_TYPE,
  TITLE,
  LOCATION,
  LAND_M2,
  CONSTRUCTION_M2,
  BEDROOMS,
  BATHROOMS,
  PRICE_TEXT,
  PRICE_AMOUNT,
  URL,
  THUMBNAIL_URL,
  AGENCY_NAME,
  ADDRESS,
  ZONE,
  PROVINCE,
  LATITUDE,
  LONGITUDE,
  _SOURCE_FILE,
  _FILE_ROW_NUMBER,
  _FILE_LAST_MODIFIED,
  _BATCH_ID
)
FROM (
  SELECT
    $1:insert_datetime::TIMESTAMP_TZ,
    $1:city::VARCHAR,
    $1:property_id::VARCHAR,
    $1:property_type::VARCHAR,
    $1:transaction_type::VARCHAR,
    $1:title::VARCHAR,
    $1:location::VARCHAR,
    $1:land_m2::NUMBER,
    $1:construction_m2::NUMBER,
    $1:bedrooms::NUMBER,
    $1:bathrooms::NUMBER,
    $1:price_text::VARCHAR,
    $1:price_amount::NUMBER,
    $1:url::VARCHAR,
    $1:thumbnail_url::VARCHAR,
    $1:agency_name::VARCHAR,
    -- Absent from files before 2026-12-25: loads as NULL.
    $1:address::VARCHAR,
    $1:zone::VARCHAR,
    $1:province::VARCHAR,
    $1:latitude::FLOAT,
    $1:longitude::FLOAT,
    METADATA$FILENAME,
    METADATA$FILE_ROW_NUMBER,
    METADATA$FILE_LAST_MODIFIED,
    SPLIT_PART(METADATA$FILENAME, '/', 2)
  FROM @BOLIVIA_REAL_ESTATE.BRONZE.STG_AZURE_LISTINGS/remax/
)
PATTERN = '.*[.]parquet'
FILE_FORMAT = (FORMAT_NAME = 'BOLIVIA_REAL_ESTATE.BRONZE.FF_PARQUET')
ON_ERROR = ABORT_STATEMENT;

COPY INTO BOLIVIA_REAL_ESTATE.BRONZE.RAW_ALFA_LISTINGS (
  INSERT_DATETIME,
  CITY,
  PROPERTY_ID,
  PROPERTY_TYPE,
  TRANSACTION_TYPE,
  TITLE,
  LOCATION,
  AREA_M2,
  BEDROOMS,
  BATHROOMS,
  PRICE_TEXT,
  PRICE_AMOUNT,
  CURRENCY,
  URL,
  THUMBNAIL_URL,
  _SOURCE_FILE,
  _FILE_ROW_NUMBER,
  _FILE_LAST_MODIFIED,
  _BATCH_ID
)
FROM (
  SELECT
    $1:insert_datetime::TIMESTAMP_TZ,
    $1:city::VARCHAR,
    $1:property_id::VARCHAR,
    $1:property_type::VARCHAR,
    $1:transaction_type::VARCHAR,
    $1:title::VARCHAR,
    $1:location::VARCHAR,
    $1:area_m2::FLOAT,
    $1:bedrooms::NUMBER,
    $1:bathrooms::NUMBER,
    $1:price_text::VARCHAR,
    $1:price_amount::FLOAT,
    $1:currency::VARCHAR,
    $1:url::VARCHAR,
    $1:thumbnail_url::VARCHAR,
    METADATA$FILENAME,
    METADATA$FILE_ROW_NUMBER,
    METADATA$FILE_LAST_MODIFIED,
    SPLIT_PART(METADATA$FILENAME, '/', 2)
  FROM @BOLIVIA_REAL_ESTATE.BRONZE.STG_AZURE_LISTINGS/alfa/
)
PATTERN = '.*[.]parquet'
FILE_FORMAT = (FORMAT_NAME = 'BOLIVIA_REAL_ESTATE.BRONZE.FF_PARQUET')
ON_ERROR = ABORT_STATEMENT;

COPY INTO BOLIVIA_REAL_ESTATE.BRONZE.RAW_FIRMACASAS_LISTINGS (
  INSERT_DATETIME,
  CITY,
  PROPERTY_ID,
  LISTING_ID,
  PROPERTY_CATEGORY,
  TRANSACTION_TYPE,
  TITLE,
  LOCATION,
  ADDRESS,
  LAND_M2,
  CONSTRUCTION_M2,
  BEDROOMS,
  BATHROOMS,
  PARKING_SPACES,
  PRICE_TEXT,
  PRICE_AMOUNT,
  CURRENCY,
  URL,
  THUMBNAIL_URL,
  AGENT_NAME,
  AGENT_PHONE,
  _SOURCE_FILE,
  _FILE_ROW_NUMBER,
  _FILE_LAST_MODIFIED,
  _BATCH_ID
)
FROM (
  SELECT
    $1:insert_datetime::TIMESTAMP_TZ,
    $1:city::VARCHAR,
    $1:property_id::VARCHAR,
    $1:listing_id::NUMBER,
    $1:property_category::VARCHAR,
    $1:transaction_type::VARCHAR,
    $1:title::VARCHAR,
    $1:location::VARCHAR,
    $1:address::VARCHAR,
    $1:land_m2::FLOAT,
    $1:construction_m2::FLOAT,
    $1:bedrooms::NUMBER,
    $1:bathrooms::NUMBER,
    $1:parking_spaces::NUMBER,
    $1:price_text::VARCHAR,
    $1:price_amount::FLOAT,
    $1:currency::VARCHAR,
    $1:url::VARCHAR,
    $1:thumbnail_url::VARCHAR,
    $1:agent_name::VARCHAR,
    $1:agent_phone::VARCHAR,
    METADATA$FILENAME,
    METADATA$FILE_ROW_NUMBER,
    METADATA$FILE_LAST_MODIFIED,
    SPLIT_PART(METADATA$FILENAME, '/', 2)
  FROM @BOLIVIA_REAL_ESTATE.BRONZE.STG_AZURE_LISTINGS/firmacasas/
)
PATTERN = '.*[.]parquet'
FILE_FORMAT = (FORMAT_NAME = 'BOLIVIA_REAL_ESTATE.BRONZE.FF_PARQUET')
ON_ERROR = ABORT_STATEMENT;
