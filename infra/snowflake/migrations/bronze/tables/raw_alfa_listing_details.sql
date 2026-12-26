-- ALFA details manually transcribed from listings opened by the user in a visible browser.
-- No page/API content is collected by the program. Grain: one row per PROPERTY_ID.
CREATE TABLE IF NOT EXISTS BOLIVIA_REAL_ESTATE.BRONZE.RAW_ALFA_LISTING_DETAILS (
  INSERT_DATETIME       TIMESTAMP_TZ COMMENT 'When the user captured the details (UTC)',
  PROPERTY_ID           VARCHAR COMMENT 'ALFA listing slug; joins RAW_ALFA_LISTINGS.PROPERTY_ID',
  URL                   VARCHAR COMMENT 'Public listing page opened by the user',
  FETCH_STATUS          VARCHAR COMMENT '''ok'', or ''not_found'' when the user confirms the listing was removed',
  ADDRESS               VARCHAR COMMENT 'Public address manually transcribed from the listing; NULL when hidden or unavailable',
  LATITUDE              FLOAT COMMENT 'Latitude (WGS84), manually transcribed; NULL when hidden or unavailable',
  LONGITUDE             FLOAT COMMENT 'Longitude (WGS84), manually transcribed; NULL when hidden or unavailable',
  LISTED_ON             DATE COMMENT 'Listing date manually transcribed; NULL when unavailable',
  _SOURCE_FILE          VARCHAR COMMENT 'Stage-relative path of the loaded file (alfa_details/<batch>/<file>)',
  _FILE_ROW_NUMBER      NUMBER COMMENT 'Row number within the source file',
  _FILE_LAST_MODIFIED   TIMESTAMP_NTZ COMMENT 'Last-modified time of the file in Azure Blob (UTC)',
  _BATCH_ID             VARCHAR COMMENT 'Detail run folder (YYYYMMDD_HHMMSS, local run time)',
  _LOADED_AT            TIMESTAMP_LTZ DEFAULT CURRENT_TIMESTAMP() COMMENT 'When the row was loaded into Snowflake'
)
COMMENT = 'Bronze: ALFA listing details manually captured by a user from a visible browser; no automated page or API extraction.';
