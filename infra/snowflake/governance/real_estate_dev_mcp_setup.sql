-- Snowflake-managed MCP server for the Bolivia real-estate project (dev).
--
-- Gives Claude Code read-only SQL access to BOLIVIA_REAL_ESTATE.GOLD through
-- the MCP server BOLIVIA_REAL_ESTATE.AI.REAL_ESTATE_MCP, as the service user
-- REAL_ESTATE_DEV_MCP_SVC restricted to the role REAL_ESTATE_DEV_MCP_READER.
--
-- Run as ACCOUNTADMIN (it owns BOLIVIA_REAL_ESTATE and is needed for the
-- resource monitor and network policy). Idempotent: every statement uses
-- IF NOT EXISTS or is a repeatable GRANT.
--
-- Not in this script (done by hand, never committed):
--   * the programmatic access token, generated in Snowsight:
--       ALTER USER REAL_ESTATE_DEV_MCP_SVC ADD PROGRAMMATIC ACCESS TOKEN claude_code
--         ROLE_RESTRICTION = 'REAL_ESTATE_DEV_MCP_READER' DAYS_TO_EXPIRY = 30;
--   * storing it in the macOS Keychain and exporting SNOWFLAKE_MCP_TOKEN.
--
-- Endpoint:
--   https://vlgigmd-xc28657.snowflakecomputing.com/api/v2/databases/BOLIVIA_REAL_ESTATE/schemas/AI/mcp-servers/REAL_ESTATE_MCP
--
-- Note: CREATE MCP SERVER has no ALTER and no COMMENT clause. Changing the tool
-- specification needs CREATE OR REPLACE, which drops the USAGE grant below:
-- re-run the grant in the same change.

USE ROLE ACCOUNTADMIN;

-- 1-2. Schemas -------------------------------------------------------------
CREATE SCHEMA IF NOT EXISTS BOLIVIA_REAL_ESTATE.GOLD
  COMMENT = 'Curated real-estate listings (C21, RE/MAX, ALFA, Firmacasas) for analysis and the MCP server';

CREATE SCHEMA IF NOT EXISTS BOLIVIA_REAL_ESTATE.AI
  COMMENT = 'AI access objects (MCP server) for the real-estate project; holds no data';

-- 3-4. Compute: X-Small, 60 s auto-suspend, 5 credits/month cap -------------
CREATE RESOURCE MONITOR IF NOT EXISTS REAL_ESTATE_DEV_MCP_RM
  WITH CREDIT_QUOTA = 5
  FREQUENCY = MONTHLY
  START_TIMESTAMP = IMMEDIATELY
  TRIGGERS
    ON 80 PERCENT DO NOTIFY
    ON 100 PERCENT DO SUSPEND;

CREATE WAREHOUSE IF NOT EXISTS REAL_ESTATE_DEV_MCP_WH
  WAREHOUSE_SIZE = XSMALL
  AUTO_SUSPEND = 60
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE
  STATEMENT_TIMEOUT_IN_SECONDS = 120
  RESOURCE_MONITOR = REAL_ESTATE_DEV_MCP_RM
  COMMENT = 'Queries run by the real-estate MCP server (dev); X-Small, 60 s auto-suspend, 5 credits/month cap';

-- 5-6. Read-only role ------------------------------------------------------
CREATE ROLE IF NOT EXISTS REAL_ESTATE_DEV_MCP_READER
  COMMENT = 'Read-only access to BOLIVIA_REAL_ESTATE.GOLD for the real-estate MCP server (dev)';

GRANT ROLE REAL_ESTATE_DEV_MCP_READER TO ROLE SYSADMIN;

GRANT USAGE ON DATABASE BOLIVIA_REAL_ESTATE TO ROLE REAL_ESTATE_DEV_MCP_READER;
GRANT USAGE ON SCHEMA BOLIVIA_REAL_ESTATE.GOLD TO ROLE REAL_ESTATE_DEV_MCP_READER;
GRANT USAGE ON SCHEMA BOLIVIA_REAL_ESTATE.AI TO ROLE REAL_ESTATE_DEV_MCP_READER;
GRANT SELECT ON ALL TABLES IN SCHEMA BOLIVIA_REAL_ESTATE.GOLD TO ROLE REAL_ESTATE_DEV_MCP_READER;
GRANT SELECT ON ALL VIEWS IN SCHEMA BOLIVIA_REAL_ESTATE.GOLD TO ROLE REAL_ESTATE_DEV_MCP_READER;
GRANT SELECT ON FUTURE TABLES IN SCHEMA BOLIVIA_REAL_ESTATE.GOLD TO ROLE REAL_ESTATE_DEV_MCP_READER;
GRANT SELECT ON FUTURE VIEWS IN SCHEMA BOLIVIA_REAL_ESTATE.GOLD TO ROLE REAL_ESTATE_DEV_MCP_READER;
GRANT USAGE ON WAREHOUSE REAL_ESTATE_DEV_MCP_WH TO ROLE REAL_ESTATE_DEV_MCP_READER;
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_USER TO ROLE REAL_ESTATE_DEV_MCP_READER;

-- 7. MCP server: one read-only SQL tool --------------------------------------
CREATE MCP SERVER IF NOT EXISTS BOLIVIA_REAL_ESTATE.AI.REAL_ESTATE_MCP
  FROM SPECIFICATION $$
tools:
  - title: "Real-estate SQL (read-only)"
    name: "real_estate_sql"
    type: "SYSTEM_EXECUTE_SQL"
    description: "Read-only SQL over the curated Bolivian real-estate listings in BOLIVIA_REAL_ESTATE.GOLD"
    config:
      read_only: true
      query_timeout: 120
      warehouse: "REAL_ESTATE_DEV_MCP_WH"
$$;

GRANT USAGE ON MCP SERVER BOLIVIA_REAL_ESTATE.AI.REAL_ESTATE_MCP TO ROLE REAL_ESTATE_DEV_MCP_READER;

-- 8-9. Service user, limited to the developer's IP ---------------------------
-- A service user needs a network policy before it can generate or use a PAT.
-- Update ALLOWED_IP_LIST when the developer's public IP changes.
CREATE NETWORK POLICY IF NOT EXISTS REAL_ESTATE_DEV_MCP_NP
  ALLOWED_IP_LIST = ('177.222.61.230')
  COMMENT = 'Limits the real-estate MCP service user to the developer''s public IP';

CREATE USER IF NOT EXISTS REAL_ESTATE_DEV_MCP_SVC
  TYPE = SERVICE
  DEFAULT_ROLE = REAL_ESTATE_DEV_MCP_READER
  DEFAULT_WAREHOUSE = REAL_ESTATE_DEV_MCP_WH
  NETWORK_POLICY = REAL_ESTATE_DEV_MCP_NP
  COMMENT = 'Service identity for Claude Code via the real-estate MCP server (dev); PAT only, no password';

GRANT ROLE REAL_ESTATE_DEV_MCP_READER TO USER REAL_ESTATE_DEV_MCP_SVC;
