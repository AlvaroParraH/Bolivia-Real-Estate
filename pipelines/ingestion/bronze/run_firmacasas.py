from __future__ import annotations

import argparse
import re
from collections import defaultdict
from datetime import datetime
from time import perf_counter

from firmacasas_scraper import export_json, scrape_listings
from publish import add_publish_arguments, preflight, publish_batch, run_timestamp

NON_ALNUM_RE = re.compile(r"[^a-z0-9_-]+")


def _slugify_city(city: str) -> str:
    normalized = city.strip().lower().replace(" ", "-")
    slug = NON_ALNUM_RE.sub("", normalized)
    return slug or "unknown"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scrape Firmacasas listings and upload them to Azure Blob")
    parser.add_argument("--limit", type=int, default=None, help="Optional max number of listings to collect")
    parser.add_argument(
        "--city-id",
        action="append",
        type=int,
        default=None,
        help="Optional Firmacasas city id filter. Repeat to include multiple cities",
    )
    add_publish_arguments(parser, total_label="listing count")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    preflight(parser, args)

    started_perf = perf_counter()
    print(f"Script started at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    timestamp = run_timestamp()

    # No category/type filter: the API returns every category, including new ones.
    completeness: list[dict] = []
    listings = scrape_listings(
        city_ids=args.city_id,
        limit=args.limit,
        completeness=completeness,
        completeness_tolerance=args.completeness_tolerance,
    )

    city_buckets: dict[str, list] = defaultdict(list)
    for listing in listings:
        city_buckets[_slugify_city(listing.city or "unknown")].append(listing)

    try:
        publish_batch(
            source="firmacasas",
            label="Firmacasas",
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
