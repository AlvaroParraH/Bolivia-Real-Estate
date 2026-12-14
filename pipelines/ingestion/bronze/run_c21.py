from __future__ import annotations

import argparse
import re
from collections import defaultdict
from datetime import datetime
from time import perf_counter

from c21_scraper import (
    DEFAULT_URLS,
    export_json,
    scrape_listings,
)
from publish import add_publish_arguments, preflight, publish_batch, run_timestamp

CITY_RE = re.compile(r"en-estado_([^/]+)")


def _slugify_city(city: str) -> str:
    slug = city.strip().lower().replace(" ", "-")
    slug = "".join(ch for ch in slug if ch.isalnum() or ch in "-_")
    return slug or "unknown"


def _normalize_urls(urls: str | tuple[str, ...]) -> list[str]:
    if isinstance(urls, str):
        return [urls]
    # Keep order stable while preventing accidental duplicate URL processing.
    return list(dict.fromkeys(url for url in urls if url))


def _city_from_url(url: str) -> str:
    match = CITY_RE.search(url)
    if not match:
        return "unknown"
    return match.group(1).replace("_", "-").lower()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scrape Century 21 Bolivia listings and upload them to Azure Blob")
    parser.add_argument("--url", default=DEFAULT_URLS, help="Search results page or pages to scrape")
    parser.add_argument("--limit", type=int, default=None, help="Optional max number of listings to collect")
    parser.add_argument(
        "--skip-map-details",
        action="store_true",
        help="Skip per-listing map page visits (much faster and lower memory usage)",
    )
    add_publish_arguments(parser)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    preflight(parser, args)

    started_perf = perf_counter()
    print(f"Script started at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    timestamp = run_timestamp()

    remaining_limit = args.limit
    city_buckets: dict[str, list] = defaultdict(list)
    # Per-search comparison of rows scraped vs. the total the site reports.
    completeness: list[dict] = []

    for base_url in _normalize_urls(args.url):
        if remaining_limit is not None and remaining_limit <= 0:
            break

        city_listings = scrape_listings(
            url=base_url,
            limit=remaining_limit,
            enrich_map_details=not args.skip_map_details,
            completeness=completeness,
            completeness_tolerance=args.completeness_tolerance,
        )
        if not city_listings:
            print(f"No listings found for city URL: {base_url}")
            continue

        city_name = city_listings[0].city or _city_from_url(base_url)
        city_buckets[_slugify_city(city_name)].extend(city_listings)
        if remaining_limit is not None:
            remaining_limit -= len(city_listings)

    try:
        publish_batch(
            source="c21",
            label="C21",
            city_buckets=city_buckets,
            completeness=completeness,
            args=args,
            timestamp=timestamp,
            export_json=export_json,
        )
    finally:
        print(f"Script finished at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Total runtime: {perf_counter() - started_perf:.2f} seconds")


if __name__ == "__main__":
    main()
