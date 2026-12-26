"""Manually capture ALFA listing details in a visible browser, then publish/load them."""

from __future__ import annotations

import detail_runner
from alfa_detail_scraper import capture_detail, polite_pause, property_id_from_url

SOURCE = detail_runner.DetailSource(
    name="alfa",
    label="ALFA",
    listings_table="RAW_ALFA_LISTINGS",
    details_table="RAW_ALFA_LISTING_DETAILS",
    fetch=lambda property_id, url: capture_detail(property_id, url),
    pause=polite_pause,
    property_id_from_url=property_id_from_url,
)

if __name__ == "__main__":
    detail_runner.main(SOURCE)
