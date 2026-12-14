from __future__ import annotations

import argparse
import os
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from time import perf_counter

from alfa_scraper import (
    DEFAULT_COMPLETENESS_TOLERANCE,
    DEFAULT_TYPE_IDS,
    PROPERTY_TYPES,
    export_json,
    listings_to_dataframe,
    scrape_listings,
)
from azure_blob_uploader import upload_files_to_azure_blob
from completeness import report_completeness


# Project root is three levels above pipelines/ingestion/bronze/; PROJECT_ROOT env var overrides it
# (set by the Airflow DAG inside containers).
PROJECT_ROOT = Path(os.getenv("PROJECT_ROOT") or Path(__file__).resolve().parents[3])
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data"
DEFAULT_LOG_FILE = PROJECT_ROOT / "logs" / "processed_files.log"
DEFAULT_BASE_NAME = "alfa_house_listings"


def _resolve_output_target(output_arg: str | None) -> tuple[Path, str]:
    if not output_arg:
        return DEFAULT_OUTPUT_DIR, DEFAULT_BASE_NAME
    output_path = Path(output_arg)
    if output_path.suffix:
        return output_path.parent, output_path.stem
    return output_path, DEFAULT_BASE_NAME


def _log_line(log_file: Path, line: str) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def build_parser() -> argparse.ArgumentParser:
    type_help = ", ".join(f"{type_id}={label}" for type_id, label in PROPERTY_TYPES.items())
    parser = argparse.ArgumentParser(description="Scrape ALFA Inmobiliaria (alfa.bo) listings")
    parser.add_argument(
        "--type",
        dest="type_ids",
        type=int,
        action="append",
        choices=sorted(PROPERTY_TYPES),
        help=f"Property type id to scrape; repeat for several (default: all). {type_help}",
    )
    parser.add_argument("--limit", type=int, default=None, help="Optional max number of listings to collect")
    parser.add_argument(
        "--completeness-tolerance",
        type=float,
        default=DEFAULT_COMPLETENESS_TOLERANCE,
        help="Accepted deviation from the listing total shown by the site, as a fraction "
        "(default 0.05: a total of 100 accepts 95-105)",
    )
    parser.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="Do not fail (and still upload) when a search is outside the accepted range",
    )
    parser.add_argument("--output", help="Output folder, or a file name whose stem is used as the base name")
    parser.add_argument("--format", choices=("json", "csv"), default="json", help="Output file format")
    parser.add_argument("--upload-azure", action="store_true", help="Upload generated files to Azure Blob Storage")
    parser.add_argument(
        "--azure-container",
        default=None,
        help="Azure Blob container name (defaults to AZURE_STORAGE_CONTAINER env var)",
    )
    parser.add_argument("--azure-prefix", default=None, help="Optional blob path prefix inside the container")
    return parser


def main() -> None:
    args = build_parser().parse_args()

    started_perf = perf_counter()
    print(f"Script started at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    type_ids = tuple(dict.fromkeys(args.type_ids)) if args.type_ids else DEFAULT_TYPE_IDS
    output_dir, base_name = _resolve_output_target(args.output)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_output_dir = output_dir / timestamp
    run_output_dir.mkdir(parents=True, exist_ok=True)

    completeness: list[dict] = []
    listings = scrape_listings(
        type_ids=type_ids,
        limit=args.limit,
        completeness=completeness,
        completeness_tolerance=args.completeness_tolerance,
    )

    # One file per department, like the other sources.
    city_buckets: dict[str, list] = defaultdict(list)
    for listing in listings:
        city_buckets[listing.city].append(listing)

    written_files: list[Path] = []
    total_rows_written = 0
    for city, grouped in sorted(city_buckets.items()):
        output_path = run_output_dir / f"{base_name}_{city}_{timestamp}.{args.format}"
        if args.format == "csv":
            # UTF-8 BOM so spreadsheet tools reliably detect Unicode accents.
            listings_to_dataframe(grouped).to_csv(output_path, index=False, encoding="utf-8-sig")
        else:
            export_json(grouped, output_path)
        _log_line(DEFAULT_LOG_FILE, f"{timestamp}\tcity={city}\trows={len(grouped)}\tfile={output_path}")
        print(f"Wrote city file: {output_path} ({len(grouped)} rows)")
        written_files.append(output_path)
        total_rows_written += len(grouped)

    completeness_failures = report_completeness(
        DEFAULT_LOG_FILE, source="alfa", run_timestamp=timestamp, completeness=completeness
    )

    print(f"Script finished at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Total runtime: {perf_counter() - started_perf:.2f} seconds")
    if not written_files:
        print("No listings found. No files were written.")
        if completeness_failures and not args.allow_incomplete:
            raise SystemExit("ALFA completeness check failed: no listings scraped.")
        return

    print(f"Wrote {total_rows_written} listings across {len(written_files)} file(s) in {run_output_dir}")
    print(f"Processed-files log updated at {DEFAULT_LOG_FILE}")

    if completeness_failures and not args.allow_incomplete:
        # Files stay in the local run folder for inspection, but are not uploaded,
        # and the non-zero exit marks the Airflow task as failed.
        raise SystemExit(
            f"ALFA completeness check failed for {len(completeness_failures)} search(es) "
            f"(tolerance +/-{args.completeness_tolerance:.0%}); not uploading. "
            "Use --allow-incomplete to override."
        )

    if args.upload_azure:
        container_name = args.azure_container or os.getenv("AZURE_STORAGE_CONTAINER", "")
        blob_prefix = args.azure_prefix if args.azure_prefix is not None else f"alfa/{timestamp}"
        print(f"Uploading {len(written_files)} file(s) to Azure Blob Storage (container={container_name}, prefix={blob_prefix})")
        _log_line(
            DEFAULT_LOG_FILE,
            f"{timestamp}\tevent=blob_upload_start\tdetail=container={container_name};prefix={blob_prefix};files={len(written_files)}",
        )
        uploaded_urls = upload_files_to_azure_blob(
            file_paths=written_files, container_name=container_name, prefix=blob_prefix
        )
        for file_path, url in zip(written_files, uploaded_urls):
            print(f"- {file_path.name} -> {url}")
            _log_line(DEFAULT_LOG_FILE, f"{timestamp}\tevent=blob_upload_success\tdetail=file={file_path};url={url}")


if __name__ == "__main__":
    main()
