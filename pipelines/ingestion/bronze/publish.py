"""Write a scraped batch, check completeness, and upload it to Azure Blob.

Shared by every runner so the publish rules are the same for all sources:

1. Before scraping, ``preflight`` checks the Azure settings, so a run that
   could never upload fails at once instead of after a long scrape.
2. After scraping, ``publish_batch`` writes one file per city into a
   temporary folder (deleted afterwards). Nothing is stored in ``data/``.
   ``--output DIR`` keeps a local copy in ``DIR/<timestamp>/`` instead.
3. The completeness check (+/- tolerance, default 5%) decides what happens:
   - pass: the files are uploaded to ``<container>/<source>/<timestamp>/``
   - fail: nothing is uploaded and the run exits non-zero (Airflow marks the
     task failed), unless ``--allow-incomplete`` is given.
   A ``--limit`` run is partial by design, so it is refused unless it is
   ``--no-upload`` (or ``--allow-incomplete``).
4. ``--no-upload`` (requires ``--output``) runs everything except the upload,
   for local testing.
"""

from __future__ import annotations

import argparse
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Sequence

from azure_blob_uploader import check_azure_settings, upload_files_to_azure_blob
from completeness import DEFAULT_COMPLETENESS_TOLERANCE, report_completeness
from parquet_export import write_parquet

# Project root is three levels above pipelines/ingestion/bronze/; PROJECT_ROOT env var overrides it
# (set by the Airflow DAG inside containers). Only the run log is kept locally.
PROJECT_ROOT = Path(os.getenv("PROJECT_ROOT") or Path(__file__).resolve().parents[3])
DEFAULT_LOG_FILE = PROJECT_ROOT / "logs" / "processed_files.log"


def add_publish_arguments(parser: argparse.ArgumentParser, *, total_label: str = "listing total") -> None:
    """Add the output, completeness and upload options every runner shares."""
    parser.add_argument(
        "--completeness-tolerance",
        type=float,
        default=DEFAULT_COMPLETENESS_TOLERANCE,
        help=f"Accepted deviation from the {total_label} reported by the site, as a fraction "
        "(default 0.05: a total of 100 accepts 95-105)",
    )
    parser.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="Upload even when the completeness check fails (the run still reports the failure)",
    )
    parser.add_argument(
        "--format", choices=("parquet", "json"), default="parquet", help="Output file format (default: parquet)"
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Also keep the files locally in OUTPUT/<timestamp>/ (default: temporary folder, deleted after upload)",
    )
    parser.add_argument(
        "--no-upload",
        action="store_true",
        help="Skip the Azure upload (local testing; requires --output)",
    )
    parser.add_argument(
        "--azure-container",
        default=None,
        help="Azure Blob container name (defaults to AZURE_STORAGE_CONTAINER env var)",
    )
    parser.add_argument(
        "--azure-prefix",
        default=None,
        help="Blob path prefix inside the container (default: <source>/<timestamp>)",
    )


def _container_name(args: argparse.Namespace) -> str:
    return args.azure_container or os.getenv("AZURE_STORAGE_CONTAINER", "")


def preflight(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Reject option combinations and missing Azure settings before scraping."""
    if args.completeness_tolerance < 0:
        parser.error("--completeness-tolerance must be >= 0")
    if getattr(args, "limit", None) is not None and not args.no_upload and not args.allow_incomplete:
        # A --limit run is partial by design, so it can never pass the +/-5% check.
        parser.error("--limit makes a partial batch that must not be uploaded: add --no-upload --output DIR")
    if args.no_upload:
        if not args.output:
            parser.error("--no-upload requires --output, otherwise the files would be discarded")
        return
    try:
        check_azure_settings(_container_name(args))
    except RuntimeError as error:
        parser.error(f"{error} (or pass --no-upload --output DIR for a local-only run)")


def log_line(line: str, log_file: Path = DEFAULT_LOG_FILE) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def run_timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


@contextmanager
def _staging_dir(output: str | None, timestamp: str) -> Iterator[Path]:
    if output:
        path = Path(output) / timestamp
        path.mkdir(parents=True, exist_ok=True)
        yield path
        return
    with tempfile.TemporaryDirectory(prefix="bolivia_real_estate_") as tmp:
        yield Path(tmp)


def publish_batch(
    *,
    source: str,
    label: str,
    city_buckets: dict[str, Sequence],
    completeness: list[dict],
    args: argparse.Namespace,
    timestamp: str,
    export_json: Callable[[list, str], None],
    log_file: Path = DEFAULT_LOG_FILE,
) -> list[str]:
    """Write, check and upload one batch; return the uploaded blob URLs.

    ``city_buckets`` maps a file-name city slug to that city's listings.
    Raises ``SystemExit`` (non-zero) when the batch is empty or the
    completeness check fails without ``--allow-incomplete``; nothing is
    uploaded in that case.
    """
    failures = report_completeness(log_file, source=source, run_timestamp=timestamp, completeness=completeness)
    tolerance = f"+/-{args.completeness_tolerance:.0%}"
    buckets = {city: list(rows) for city, rows in sorted(city_buckets.items()) if rows}
    total_rows = sum(len(rows) for rows in buckets.values())

    if not buckets:
        print("No listings found. Nothing to write or upload.")
        if args.allow_incomplete:
            return []
        raise SystemExit(f"{label} completeness check failed: no listings scraped.")

    with _staging_dir(args.output, timestamp) as staging:
        files: list[Path] = []
        for city, rows in buckets.items():
            path = staging / f"{source}_house_listings_{city}_{timestamp}.{args.format}"
            if args.format == "parquet":
                write_parquet(rows, path)
            else:
                export_json(rows, str(path))
            log_line(f"{timestamp}\tcity={city}\trows={len(rows)}\tfile={path.name}", log_file)
            files.append(path)
        print(f"Wrote {total_rows} listings across {len(files)} file(s)" + (f" in {staging}" if args.output else ""))

        if failures and not args.allow_incomplete:
            log_line(f"{timestamp}\tevent=blob_upload_skipped\tdetail=completeness_failed;searches={len(failures)}", log_file)
            raise SystemExit(
                f"{label} completeness check failed for {len(failures)} search(es) ({tolerance}); "
                "nothing uploaded. Use --allow-incomplete to override."
            )
        if failures:
            print(f"WARNING: completeness check failed ({tolerance}); uploading anyway (--allow-incomplete).")

        if args.no_upload:
            print("Upload skipped (--no-upload).")
            return []

        container = _container_name(args)
        prefix = args.azure_prefix if args.azure_prefix is not None else f"{source}/{timestamp}"
        print(f"Completeness check passed ({tolerance}). Uploading {len(files)} file(s) to {container}/{prefix}")
        log_line(
            f"{timestamp}\tevent=blob_upload_start\tdetail=container={container};prefix={prefix};files={len(files)}",
            log_file,
        )
        # Drop the query string: with SAS auth the blob URL carries the token.
        urls = [url.split("?", 1)[0] for url in upload_files_to_azure_blob(file_paths=files, container_name=container, prefix=prefix)]
        for path, url in zip(files, urls):
            print(f"- {path.name} -> {url}")
            log_line(f"{timestamp}\tevent=blob_upload_success\tdetail=file={path.name};url={url}", log_file)
        return urls
