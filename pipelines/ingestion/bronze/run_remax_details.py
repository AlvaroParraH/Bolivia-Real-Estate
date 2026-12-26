"""Fetch RE/MAX listing details once per listing, upload them and load them into Bronze.

To-do list: listing slugs in BRONZE.RAW_REMAX_LISTINGS without a row in
BRONZE.RAW_REMAX_LISTING_DETAILS. See detail_runner.py for the run flow.
"""

from __future__ import annotations

import detail_runner
from remax_detail_scraper import fetch_detail, polite_pause, property_id_from_url

SOURCE = detail_runner.DetailSource(
    name="remax",
    label="RE/MAX",
    listings_table="RAW_REMAX_LISTINGS",
    details_table="RAW_REMAX_LISTING_DETAILS",
    fetch=lambda property_id, url: fetch_detail(property_id, url),
    pause=lambda: polite_pause(),
    property_id_from_url=property_id_from_url,
)

if __name__ == "__main__":
    detail_runner.main(SOURCE)
