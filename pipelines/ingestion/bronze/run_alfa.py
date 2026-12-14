from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
from time import perf_counter

from alfa_scraper import (
    DEFAULT_TYPE_IDS,
    PROPERTY_TYPES,
    export_json,
    scrape_listings,
)
from publish import add_publish_arguments, preflight, publish_batch, run_timestamp


def build_parser() -> argparse.ArgumentParser:
    type_help = ", ".join(f"{type_id}={label}" for type_id, label in PROPERTY_TYPES.items())
    parser = argparse.ArgumentParser(
        description="Scrape ALFA Inmobiliaria (alfa.bo) listings and upload them to Azure Blob"
    )
    parser.add_argument(
        "--type",
        dest="type_ids",
        type=int,
        action="append",
        choices=sorted(PROPERTY_TYPES),
        help=f"Property type id to scrape; repeat for several (default: all). {type_help}",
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

    type_ids = tuple(dict.fromkeys(args.type_ids)) if args.type_ids else DEFAULT_TYPE_IDS
    completeness: list[dict] = []
    listings = scrape_listings(
        type_ids=type_ids,
        limit=args.limit,
        completeness=completeness,
        completeness_tolerance=args.completeness_tolerance,
    )

    # One file per department (already a slug), like the other sources.
    city_buckets: dict[str, list] = defaultdict(list)
    for listing in listings:
        city_buckets[listing.city].append(listing)

    try:
        publish_batch(
            source="alfa",
            label="ALFA",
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
