# Snowflake governance

Keep reviewed role definitions in `roles/`, privilege changes in `grants/`,
and ownership changes in `ownership/`. Use approved names and least privilege;
these folders do not authorize any account changes.

Confirm the target account/environment, provisioning role, object scope,
deployment order, approvals, and rollback before applying SQL. Never store
credentials here. No roles, grants, or ownership changes are generated or run
by initialization.
