-- Storage integration for the scraper container in Azure Blob (account blobprojects, container bolivia-real-estate).
-- Already exists in the account: created 2026-12-23 by ACCOUNTADMIN, which owns it. This file records its definition.
-- Used by the stage BOLIVIA_REAL_ESTATE.BRONZE.STG_AZURE_LISTINGS. No secret is stored: Snowflake authenticates
-- through its multi-tenant app in the Azure tenant below.
--
-- Requires ACCOUNTADMIN (or a role with CREATE INTEGRATION on the account).
-- After a first-time create, run DESCRIBE STORAGE INTEGRATION AZURE_BOLIVIA_REAL_ESTATE, open AZURE_CONSENT_URL
-- to grant consent, then give the app AZURE_MULTI_TENANT_APP_NAME the "Storage Blob Data Reader" role on the container.
--
-- Do not use CREATE OR REPLACE: it generates a new Azure app identity, which breaks the consent and the role
-- assignment in Azure, and the stages that use the integration stop working.
USE ROLE ACCOUNTADMIN;

CREATE STORAGE INTEGRATION IF NOT EXISTS AZURE_BOLIVIA_REAL_ESTATE
  TYPE = EXTERNAL_STAGE
  STORAGE_PROVIDER = 'AZURE'
  ENABLED = TRUE
  AZURE_TENANT_ID = '327b9747-2905-4026-b2fb-40ea0944dec5'
  STORAGE_ALLOWED_LOCATIONS = ('azure://blobprojects.blob.core.windows.net/bolivia-real-estate/')
  COMMENT = 'Read access intended for Bolivia real estate ingestion from Azure Blob Storage.';
