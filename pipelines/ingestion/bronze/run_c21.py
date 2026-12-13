from __future__ import annotations

import argparse
import os
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from time import perf_counter

from azure_blob_uploader import upload_files_to_azure_blob
from c21_scraper import (
    DEFAULT_COMPLETENESS_TOLERANCE,
    DEFAULT_URLS,
    export_json,
    listings_to_dataframe,
    scrape_listings,
)


# Project root is three levels above pipelines/ingestion/bronze/; PROJECT_ROOT env var overrides it
# (set by the Airflow DAG inside containers).
PROJECT_ROOT = Path(os.getenv("PROJECT_ROOT") or Path(__file__).resolve().parents[3])
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data"
DEFAULT_LOG_FILE = PROJECT_ROOT / "logs" / "processed_files.log"
CITY_RE = re.compile(r"en-estado_([^/]+)")


def _resolve_output_target(output_arg: str | None) -> tuple[Path, str]:
    if not output_arg:
        return DEFAULT_OUTPUT_DIR, "c21_house_listings"

    output_path = Path(output_arg)
    if output_path.suffix:
        return output_path.parent, output_path.stem

    return output_path, "c21_house_listings"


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


OUT_OF_RANGE_STATUSES = ("below_range", "above_range", "unknown")


def _report_completeness(log_file: Path, *, run_timestamp: str, completeness: list[dict]) -> list[dict]:
    """Print and log scraped vs. site-reported totals; return searches outside the accepted range."""
    if not completeness:
        return []
    expected = sum(item["expected"] or 0 for item in completeness)
    scraped = sum(item["scraped"] for item in completeness)
    failed = [item for item in completeness if item["status"] in OUT_OF_RANGE_STATUSES]
    tolerance = completeness[0]["tolerance"]

    print(
        f"Completeness: scraped {scraped} of {expected} listings reported by c21.com.bo "
        f"(tolerance +/-{tolerance:.0%}); {len(completeness) - len(failed)}/{len(completeness)} searches accepted"
    )
    for item in failed:
        if item["status"] == "unknown":
            print(f"  UNKNOWN total (heading not found): {item['url']}")
        else:
            print(
                f"  {item['status'].upper()} {item['heading'] or item['url']}: scraped {item['scraped']}, "
                f"accepted {item['min_accepted']:g}-{item['max_accepted']:g}"
            )

    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        for item in completeness:
            handle.write(
                f"{run_timestamp}\tevent=c21_completeness\tstatus={item['status']}"
                f"\tcity={item['city']}\texpected={item['expected']}\tscraped={item['scraped']}"
                f"\tmin_accepted={item['min_accepted']}\tmax_accepted={item['max_accepted']}"
                f"\tpages={item['pages']}\turl={item['url']}\n"
            )
    return failed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scrape Century 21 Bolivia listings")
    parser.add_argument("--url", default=DEFAULT_URLS, help="Search results page or pages to scrape")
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
    parser.add_argument(
        "--skip-map-details",
        action="store_true",
        help="Skip per-listing map page visits (much faster and lower memory usage)",
    )
    parser.add_argument("--output", help="Write results to a file instead of stdout")
    parser.add_argument(
        "--format",
        choices=("json", "csv"),
        default="json",
        help="Output format when --output is provided",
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

    urls = _normalize_urls(args.url)
    output_dir, base_name = _resolve_output_target(args.output)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_output_dir = output_dir / timestamp

    run_output_dir.mkdir(parents=True, exist_ok=True)
    remaining_limit = args.limit
    city_buckets: dict[str, list] = defaultdict(list)
    # Per-search comparison of rows scraped vs. the total the site reports.
    completeness: list[dict] = []
    written_files: list[Path] = []
    total_rows_written = 0

    for base_url in urls:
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

        city_name = city_listings[0].city if city_listings else _city_from_url(base_url)
        city_buckets[city_name].extend(city_listings)

        if remaining_limit is not None:
            remaining_limit -= len(city_listings)

    for city_name, grouped_listings in sorted(city_buckets.items()):
        if not grouped_listings:
            continue

        city_frame = listings_to_dataframe(grouped_listings)
        city_slug = _slugify_city(city_name)
        output_path = run_output_dir / f"{base_name}_{city_slug}_{timestamp}.{args.format}"

        if args.format == "csv":
            # Use UTF-8 BOM so spreadsheet tools reliably detect Unicode accents.
            city_frame.to_csv(output_path, index=False, encoding="utf-8-sig")
        else:
            export_json(grouped_listings, str(output_path))

        _log_processed_file(
            DEFAULT_LOG_FILE,
            run_timestamp=timestamp,
            city=city_name,
            row_count=len(city_frame),
            output_path=output_path,
        )

        print(f"Wrote city file: {output_path} ({len(city_frame)} rows)")
        written_files.append(output_path)
        total_rows_written += len(city_frame)

    completeness_failures = _report_completeness(
        DEFAULT_LOG_FILE, run_timestamp=timestamp, completeness=completeness
    )

    ended_at = datetime.now()
    elapsed_seconds = perf_counter() - started_perf
    print(f"Script finished at {ended_at.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Total runtime: {elapsed_seconds:.2f} seconds")
    if not written_files:
        print("No listings found. No files were written.")
        if completeness_failures and not args.allow_incomplete:
            raise SystemExit("C21 completeness check failed: no listings scraped.")
        return

    print(f"Wrote {total_rows_written} listings across {len(written_files)} file(s):")
    for file_path in sorted(written_files):
        print(f"- {file_path}")
    print(f"Run output directory: {run_output_dir}")
    print(f"Processed-files log updated at {DEFAULT_LOG_FILE}")

    if completeness_failures and not args.allow_incomplete:
        # Files stay in the local run folder for inspection, but are not uploaded,
        # and the non-zero exit marks the Airflow task as failed.
        raise SystemExit(
            f"C21 completeness check failed for {len(completeness_failures)} search(es) "
            f"(tolerance +/-{args.completeness_tolerance:.0%}); not uploading. "
            "Use --allow-incomplete to override."
        )

    if args.upload_azure:
        container_name = args.azure_container or os.getenv("AZURE_STORAGE_CONTAINER", "")
        default_prefix = f"c21/{timestamp}"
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
