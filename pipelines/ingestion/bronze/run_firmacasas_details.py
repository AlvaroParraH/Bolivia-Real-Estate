"""Fetch Firmacasas listing details once per listing, upload them and load them into Bronze.

To-do list: listing codes in BRONZE.RAW_FIRMACASAS_LISTINGS without a row in
BRONZE.RAW_FIRMACASAS_LISTING_DETAILS. See detail_runner.py for the run flow.

With --listing-url the code is not known before the request, so the numeric
id stands in for it until the API answers (a 404 keeps the numeric id).
"""

from __future__ import annotations

import detail_runner
from firmacasas_detail_scraper import fetch_detail, listing_id_from_url, polite_pause

SOURCE = detail_runner.DetailSource(
    name="firmacasas",
    label="Firmacasas",
    listings_table="RAW_FIRMACASAS_LISTINGS",
    details_table="RAW_FIRMACASAS_LISTING_DETAILS",
    fetch=lambda property_id, url: fetch_detail(property_id, url),
    pause=lambda: polite_pause(),
    property_id_from_url=lambda url: str(listing_id_from_url(url)),
)

if __name__ == "__main__":
    detail_runner.main(SOURCE)
