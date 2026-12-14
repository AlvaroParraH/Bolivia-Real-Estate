from __future__ import annotations

import argparse
import os
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from time import perf_counter

from azure_blob_uploader import upload_files_to_azure_blob
from completeness import report_completeness
from parquet_export import write_parquet
from firmacasas_scraper import (
    DEFAULT_COMPLETENESS_TOLERANCE,
    export_json,
    scrape_listings,
)


# Project root is three levels above pipelines/ingestion/bronze/; PROJECT_ROOT env var overrides it
# (set by the Airflow DAG inside containers).
PROJECT_ROOT = Path(os.getenv("PROJECT_ROOT") or Path(__file__).resolve().parents[3])
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data"
DEFAULT_LOG_FILE = PROJECT_ROOT / "logs" / "processed_files.log"
NON_ALNUM_RE = re.compile(r"[^a-z0-9_-]+")


def _resolve_output_target(output_arg: str | None) -> tuple[Path, str]:
    if not output_arg:
        return DEFAULT_OUTPUT_DIR, "firmacasas_house_listings"

    output_path = Path(output_arg)
    if output_path.suffix:
        return output_path.parent, output_path.stem

    return output_path, "firmacasas_house_listings"


def _slugify_city(city: str) -> str:
    normalized = city.strip().lower().replace(" ", "-")
    slug = NON_ALNUM_RE.sub("", normalized)
    return slug or "unknown"


def _log_processed_file(
    log_file: Path,
    *,
    run_timestamp: str,
    city: str,
    row_count: int,
    output_path: Path,
) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        handle.write(
            f"{run_timestamp}\tcity={city}\trows={row_count}\tfile={output_path}\n"
        )


def _log_blob_upload_event(
    log_file: Path,
    *,
    run_timestamp: str,
    event: str,
    detail: str,
) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        handle.write(f"{run_timestamp}\tevent={event}\tdetail={detail}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scrape Firmacasas listings")
    parser.add_argument("--limit", type=int, default=None, help="Optional max number of listings to collect")
    parser.add_argument("--city-id", action="append", type=int, default=None, help="Optional Firmacasas city id filter. Repeat to include multiple cities")
    parser.add_argument(
        "--completeness-tolerance",
        type=float,
        default=DEFAULT_COMPLETENESS_TOLERANCE,
        help="Accepted deviation from the listing count reported by the API, as a fraction "
        "(default 0.05: a count of 100 accepts 95-105)",
    )
    parser.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="Do not fail (and still upload) when the scrape is outside the accepted range",
    )
    parser.add_argument("--output", help="Write results to a file instead of stdout")
    parser.add_argument(
        "--format",
        choices=("parquet", "json"),
        default="parquet",
        help="Output file format (default: parquet)",
    )
    parser.add_argument(
        "--upload-azure",
        action="store_true",
        help="Upload generated files to Azure Blob Storage",
    )
    parser.add_argument(
        "--azure-container",
        default=None,
        help="Azure Blob container name (defaults to AZURE_STORAGE_CONTAINER env var)",
    )
    parser.add_argument(
        "--azure-prefix",
        default=None,
        help="Optional blob path prefix inside the container",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    started_at = datetime.now()
    started_perf = perf_counter()
    print(f"Script started at {started_at.strftime('%Y-%m-%d %H:%M:%S')}")

    output_dir, base_name = _resolve_output_target(args.output)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_output_dir = output_dir / timestamp
    run_output_dir.mkdir(parents=True, exist_ok=True)

    # No category/type filter: the API returns every category, including new ones.
    completeness: list[dict] = []
    listings = scrape_listings(
        city_ids=args.city_id,
        limit=args.limit,
        completeness=completeness,
        completeness_tolerance=args.completeness_tolerance,
    )

    if not listings:
        report_completeness(DEFAULT_LOG_FILE, source="firmacasas", run_timestamp=timestamp, completeness=completeness)
        print("No listings found. No files were written.")
        if not args.allow_incomplete:
            raise SystemExit("Firmacasas completeness check failed: no listings scraped.")
        return

    city_buckets: dict[str, list] = defaultdict(list)
    for listing in listings:
        city_buckets[listing.city or "unknown"].append(listing)

    written_files: list[Path] = []
    total_rows_written = 0

    for city_name, city_listings in sorted(city_buckets.items()):
        city_slug = _slugify_city(city_name)
        output_path = run_output_dir / f"{base_name}_{city_slug}_{timestamp}.{args.format}"

        if args.format == "parquet":
            write_parquet(city_listings, output_path)
        else:
            export_json(city_listings, output_path)

        _log_processed_file(
            DEFAULT_LOG_FILE,
            run_timestamp=timestamp,
            city=city_name,
            row_count=len(city_listings),
            output_path=output_path,
        )

        print(f"Wrote city file: {output_path} ({len(city_listings)} rows)")
        written_files.append(output_path)
        total_rows_written += len(city_listings)

    completeness_failures = report_completeness(
        DEFAULT_LOG_FILE, source="firmacasas", run_timestamp=timestamp, completeness=completeness
    )

    ended_at = datetime.now()
    elapsed_seconds = perf_counter() - started_perf
    print(f"Script finished at {ended_at.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Total runtime: {elapsed_seconds:.2f} seconds")
    print(f"Wrote {total_rows_written} listings across {len(written_files)} file(s):")
    for file_path in sorted(written_files):
        print(f"- {file_path}")
    print(f"Run output directory: {run_output_dir}")
    print(f"Processed-files log updated at {DEFAULT_LOG_FILE}")

    if completeness_failures and not args.allow_incomplete:
        # Files stay in the local run folder for inspection, but are not uploaded,
        # and the non-zero exit marks the Airflow task as failed.
        raise SystemExit(
            f"Firmacasas completeness check failed (tolerance +/-{args.completeness_tolerance:.0%}); "
            "not uploading. Use --allow-incomplete to override."
        )

    if args.upload_azure:
        container_name = args.azure_container or os.getenv("AZURE_STORAGE_CONTAINER", "")
        default_prefix = f"firmacasas/{timestamp}"
        blob_prefix = args.azure_prefix if args.azure_prefix is not None else default_prefix
        print(
            f"Uploading {len(written_files)} file(s) to Azure Blob Storage "
            f"(container={container_name}, prefix={blob_prefix})"
        )
        _log_blob_upload_event(
            DEFAULT_LOG_FILE,
            run_timestamp=timestamp,
            event="blob_upload_start",
            detail=f"container={container_name};prefix={blob_prefix};files={len(written_files)}",
        )
        uploaded_urls = upload_files_to_azure_blob(
            file_paths=written_files,
            container_name=container_name,
            prefix=blob_prefix,
        )
        print(f"Uploaded {len(uploaded_urls)} file(s) to Azure Blob Storage:")
        for file_path, url in zip(written_files, uploaded_urls):
            print(f"- {file_path.name} -> {url}")
            _log_blob_upload_event(
                DEFAULT_LOG_FILE,
                run_timestamp=timestamp,
                event="blob_upload_success",
                detail=f"file={file_path};url={url}",
            )


if __name__ == "__main__":
    main()