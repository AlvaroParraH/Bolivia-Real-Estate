"""Fetch Century 21 listing details once per listing, upload them and load them into Bronze.

To-do list: C21 listing ids in BRONZE.RAW_C21_LISTINGS without a row in
BRONZE.RAW_C21_LISTING_DETAILS. Listings that have left the site are included:
C21 still answers for most of them, with their final status (e.g. 'cerrada').

With --recheck-gone it instead fetches again the listings missing from the latest
scrape that were last seen without a final status, to learn whether they were
sold or rented, expired or were cancelled.

See detail_runner.py for the run flow (parts, upload, load, lock, retries).
"""

from __future__ import annotations

import re

import detail_runner
from c21_detail_scraper import fetch_detail, polite_pause

PROPERTY_ID_RE = re.compile(r"/propiedad/(\d+)")


def property_id_from_url(url: str) -> str:
    match = PROPERTY_ID_RE.search(url)
    if not match:
        raise ValueError(f"No listing id in URL: {url!r}")
    return match.group(1)


SOURCE = detail_runner.DetailSource(
    name="c21",
    label="C21",
    listings_table="RAW_C21_LISTINGS",
    details_table="RAW_C21_LISTING_DETAILS",
    fetch=lambda property_id, url: fetch_detail(property_id, url),
    pause=lambda: polite_pause(),
    property_id_from_url=property_id_from_url,
    final_statuses=("cerrada", "expirada", "cancelada"),
)

if __name__ == "__main__":
    detail_runner.main(SOURCE)
