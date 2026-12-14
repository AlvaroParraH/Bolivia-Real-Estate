from __future__ import annotations

import argparse
import re
from collections import defaultdict
from datetime import datetime
from time import perf_counter

from publish import DEFAULT_LOG_FILE, add_publish_arguments, preflight, publish_batch, run_timestamp
from remax_scraper import (
    ALL_LISTINGS_URL,
    CATEGORY_URLS,
    export_json,
    scrape_listings,
)

CITY_RE = re.compile(r"/search/(?:[^/]+/)*([^/?#]+)")


def _slugify_city(city: str) -> str:
    slug = city.strip().lower().replace(" ", "-")
    slug = "".join(ch for ch in slug if ch.isalnum() or ch in "-_")
    return slug or "unknown"


def _normalize_urls(urls: str | tuple[str, ...]) -> list[str]:
    if isinstance(urls, str):
        return [urls]
    return [url for url in urls if url]


def _city_from_url(url: str) -> str:
    match = CITY_RE.search(url)
    if not match:
        return "unknown"
    return match.group(1).replace("_", "-").lower()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scrape RE/MAX Bolivia listings and upload them to Azure Blob")
    parser.add_argument(
        "--scope",
        choices=("all", "categories"),
        default="all",
        help="all: one whole-site search (every property and transaction type, default); "
        "categories: separate searches for houses/apartments/land for sale, rent and anticretico",
    )
    parser.add_argument(
        "--url",
        action="append",
        default=None,
        help="Scrape this search URL instead of --scope; repeat for several URLs",
    )
    parser.add_argument("--limit", type=int, default=None, help="Optional max number of listings to collect")
    add_publish_arguments(parser)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    preflight(parser, args)

    started_perf = perf_counter()
    print(f"Script started at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    timestamp = run_timestamp()

    if args.url:
        urls = _normalize_urls(tuple(args.url))
    elif args.scope == "categories":
        urls = list(CATEGORY_URLS)
    else:
        urls = [ALL_LISTINGS_URL]

    remaining_limit = args.limit
    # Listings are grouped by their own city (one file per city), because a single
    # RE/MAX search URL returns listings from many cities.
    city_buckets: dict[str, list] = defaultdict(list)
    # Per-search comparison of rows read vs. the total the site reports.
    completeness: list[dict] = []

    for base_url in urls:
        if remaining_limit is not None and remaining_limit <= 0:
            break

        city_listings = scrape_listings(
            url=base_url,
            limit=remaining_limit,
            pagination_log_file=DEFAULT_LOG_FILE,
            pagination_log_run_id=timestamp,
            completeness=completeness,
            completeness_tolerance=args.completeness_tolerance,
        )
        if not city_listings:
            print(f"No listings found for city URL: {base_url}")
            continue

        fallback_city = _city_from_url(base_url)
        for listing in city_listings:
            city_buckets[_slugify_city(listing.city or fallback_city)].append(listing)
        if remaining_limit is not None:
            remaining_limit -= len(city_listings)

    try:
        publish_batch(
            source="remax",
            label="RE/MAX",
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
