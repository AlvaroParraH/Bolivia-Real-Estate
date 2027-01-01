# Local tests

Keep Python unit tests here. Use mocks or fixtures for external systems; tests should
not require Snowflake credentials or make account calls unless a separately
approved integration-test workflow explicitly provides them.

## Current tests

- `test_c21_completeness.py`: C21 completeness validator (±tolerance interval)
  and results-heading parsing.
- `test_remax_searches.py`: RE/MAX search configuration and rows-read
  validation.
- `test_alfa_parsing.py`: ALFA price/area number parsing, listing-card
  parsing (including sale-and-rent cards) and results-page total/last page.
- `test_alfa_details.py`: public-page parsing, privacy allow-list, URL validation,
  rate pacing, retry behavior, Parquet schema and runner/load wiring (network mocked).
- `test_c21_details.py`, `test_remax_details.py`, `test_firmacasas_details.py`:
  detail fields, no personal data in the records, missing or hidden
  coordinates, photos, 404s, Parquet types, and the to-do query and COPY
  statement of each source. The C21 file also covers the shared runner: the
  lock, stopping after repeated errors, and the `--recheck-gone` list.
- `test_remax_city.py`, `test_remax_location.py`: RE/MAX city, address, zone,
  province and coordinates come from the structured location data.
- `test_run_weekly.py`: weekly run order, `--from`/`--skip`, stopping at the first
  failure, sign-in check before scraping and one run at a time.
- `test_firmacasas_completeness.py`: Firmacasas unfiltered request, category
  labels and completeness against the API `count` (API mocked).
- `test_completeness_all_sources.py`: the shared ±5% tolerance and its
  boundaries, the ±5% default in all four scrapers and runners, and ALFA
  completeness (complete, missing page, `--limit`).
- `test_publish.py`: upload only when the ±5% check passes (Azure mocked),
  temporary files deleted, `--limit` and missing Azure settings refused before
  scraping, SAS token never logged.
- `test_parquet_export.py`: typed Parquet schema per source, round trip, empty
  columns keep their type, mistyped values fail the write.

dbt models have their own data tests, defined in the `.yml` files under
`pipelines/dbt/` and run in Snowflake by `dbt build`.

Run from the project root:

```bash
uv run python -m unittest discover -s tests -v
```
