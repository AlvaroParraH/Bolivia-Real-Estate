"""Fetch authorized ALFA listing details, then publish/load them."""

from __future__ import annotations

import detail_runner
from alfa_scraper import assert_allowed_by_robots
from alfa_detail_scraper import fetch_detail, polite_pause, property_id_from_url


def _authorized_fetcher():
    robots_checked = False

    def fetch(property_id: str, url: str):
        nonlocal robots_checked
        if not robots_checked:
            assert_allowed_by_robots([url])
            polite_pause()
            robots_checked = True
        return fetch_detail(property_id, url)

    return fetch


SOURCE = detail_runner.DetailSource(
    name="alfa",
    label="ALFA",
    listings_table="RAW_ALFA_LISTINGS",
    details_table="RAW_ALFA_LISTING_DETAILS",
    fetch=_authorized_fetcher(),
    pause=polite_pause,
    property_id_from_url=property_id_from_url,
)

if __name__ == "__main__":
    detail_runner.main(SOURCE)
