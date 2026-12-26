"""Fetch Century 21 listing details once per listing and upload them to Azure Blob.

Which listings: every C21 listing id in BRONZE.RAW_C21_LISTINGS (any batch)
that has no row yet in BRONZE.RAW_C21_LISTING_DETAILS. One Snowflake query
builds that list, so a listing is requested once and never again. Listings
that have left the site are included: C21 still answers for most of them,
with their final status (e.g. 'cerrada').

Resuming: records are written and uploaded in parts (default 500 listings) to
``<container>/c21_details/<timestamp>/``. If a run stops, the uploaded parts
are kept; load them into Bronze (load_bronze_listings.sql) before the next run
and it carries on with the listings still missing. A lock file prevents two
runs at the same time.

Errors (timeouts, 5xx) are not recorded, so those listings are retried on the
next run. A 404 is recorded as 'not_found' and not retried.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Iterator, Sequence

from azure_blob_uploader import check_azure_settings, upload_files_to_azure_blob
from c21_detail_scraper import FETCH_NOT_FOUND, ListingDetail, fetch_detail, polite_pause
from parquet_export import write_parquet
from publish import PROJECT_ROOT, log_line, run_timestamp

SOURCE = "c21_details"
DEFAULT_CONNECTION = "bolivia-real-estate-dev"
DEFAULT_ROLE = "REAL_ESTATE_DEV_INGESTOR"
DEFAULT_WAREHOUSE = "COMPUTE_WH"
DEFAULT_PART_SIZE = 500
DEFAULT_MAX_CONSECUTIVE_ERRORS = 20
LOCK_FILE = PROJECT_ROOT / "logs" / "c21_details.lock"
PROPERTY_ID_RE = re.compile(r"/propiedad/(\d+)")

# One row per listing id never fetched before; the most recent URL wins when the slug changed.
TODO_SQL = """
select listings.property_id, max_by(listings.url, listings.insert_datetime) as url
from BOLIVIA_REAL_ESTATE.BRONZE.RAW_C21_LISTINGS as listings
where listings.property_id is not null
  and listings.url is not null
  and not exists (
    select 1
    from BOLIVIA_REAL_ESTATE.BRONZE.RAW_C21_LISTING_DETAILS as details
    where details.property_id = listings.property_id
  )
group by listings.property_id
order by listings.property_id
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch C21 listing details (once per listing) and upload them to Azure Blob"
    )
    parser.add_argument(
        "--listing-url",
        action="append",
        default=None,
        help="Fetch only this listing page (repeatable); skips the Snowflake to-do query",
    )
    parser.add_argument("--limit", type=int, default=None, help="Fetch at most this many listings")
    parser.add_argument(
        "--part-size",
        type=int,
        default=DEFAULT_PART_SIZE,
        help=f"Listings per uploaded file (default {DEFAULT_PART_SIZE})",
    )
    parser.add_argument(
        "--max-consecutive-errors",
        type=int,
        default=DEFAULT_MAX_CONSECUTIVE_ERRORS,
        help="Stop when this many requests in a row fail, e.g. the site is down or blocking "
        f"(default {DEFAULT_MAX_CONSECUTIVE_ERRORS})",
    )
    parser.add_argument(
        "--snowflake-connection",
        default=os.getenv("SNOWFLAKE_CONNECTION_NAME") or DEFAULT_CONNECTION,
        help="Snowflake CLI connection name for the to-do query "
        f"(default SNOWFLAKE_CONNECTION_NAME or {DEFAULT_CONNECTION})",
    )
    parser.add_argument("--snowflake-role", default=DEFAULT_ROLE, help=f"Role for the to-do query (default {DEFAULT_ROLE})")
    parser.add_argument(
        "--snowflake-warehouse", default=DEFAULT_WAREHOUSE, help=f"Warehouse for the to-do query (default {DEFAULT_WAREHOUSE})"
    )
    parser.add_argument(
        "--output", default=None, help="Also keep the files locally in OUTPUT/<timestamp>/ (default: not kept)"
    )
    parser.add_argument("--no-upload", action="store_true", help="Skip the Azure upload (requires --output)")
    parser.add_argument(
        "--azure-container", default=None, help="Azure Blob container (defaults to AZURE_STORAGE_CONTAINER)"
    )
    return parser


def _container_name(args: argparse.Namespace) -> str:
    return args.azure_container or os.getenv("AZURE_STORAGE_CONTAINER", "")


def preflight(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.part_size < 1:
        parser.error("--part-size must be >= 1")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be >= 1")
    if args.no_upload:
        if not args.output:
            parser.error("--no-upload requires --output, otherwise the files would be discarded")
        return
    try:
        check_azure_settings(_container_name(args))
    except RuntimeError as error:
        parser.error(f"{error} (or pass --no-upload --output DIR for a local-only run)")


def property_id_from_url(url: str) -> str:
    match = PROPERTY_ID_RE.search(url)
    if not match:
        raise ValueError(f"No listing id in URL: {url!r}")
    return match.group(1)


def todo_from_urls(urls: Sequence[str]) -> list[tuple[str, str]]:
    """(property_id, url) pairs for explicit URLs, one per listing id."""
    pairs: dict[str, str] = {}
    for url in urls:
        pairs.setdefault(property_id_from_url(url), url.strip())
    return list(pairs.items())


def todo_from_snowflake(connection: str, role: str, warehouse: str) -> list[tuple[str, str]]:
    import snowflake.connector  # imported here so the parser and tests do not need it

    with snowflake.connector.connect(connection_name=connection, role=role, warehouse=warehouse) as conn:
        with conn.cursor() as cursor:
            cursor.execute(TODO_SQL)
            return [(str(property_id), str(url)) for property_id, url in cursor.fetchall()]


@contextmanager
def run_lock(path: Path = LOCK_FILE) -> Iterator[None]:
    """Refuse to start while another detail run holds the lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise SystemExit(
            f"Another C21 detail run seems to be active (lock file {path}). "
            "If no run is active (e.g. the last one was killed), delete the file and retry."
        ) from None
    try:
        os.write(handle, f"pid={os.getpid()} started={datetime.now().isoformat(timespec='seconds')}\n".encode())
        os.close(handle)
        yield
    finally:
        path.unlink(missing_ok=True)


class PartWriter:
    """Writes records in numbered Parquet parts and uploads each part when it is full."""

    def __init__(self, args: argparse.Namespace, timestamp: str, staging: Path) -> None:
        self.args = args
        self.timestamp = timestamp
        self.staging = staging
        self.prefix = f"{SOURCE}/{timestamp}"
        self.pending: list[ListingDetail] = []
        self.parts = 0
        self.rows_written = 0

    def add(self, record: ListingDetail) -> None:
        self.pending.append(record)
        if len(self.pending) >= self.args.part_size:
            self.flush()

    def flush(self) -> None:
        if not self.pending:
            return
        self.parts += 1
        path = self.staging / f"c21_listing_details_{self.timestamp}_part{self.parts:04d}.parquet"
        write_parquet(self.pending, path)
        log_line(f"{self.timestamp}\tsource={SOURCE}\trows={len(self.pending)}\tfile={path.name}")
        if self.args.no_upload:
            print(f"Wrote {path} ({len(self.pending)} rows; upload skipped)")
        else:
            url = upload_files_to_azure_blob(
                file_paths=[path], container_name=_container_name(self.args), prefix=self.prefix
            )[0].split("?", 1)[0]
            log_line(f"{self.timestamp}\tevent=blob_upload_success\tdetail=file={path.name};url={url}")
            print(f"Uploaded part {self.parts} ({len(self.pending)} rows) -> {url}")
            if not self.args.output:
                path.unlink(missing_ok=True)
        self.rows_written += len(self.pending)
        self.pending = []


def _staging_dir(args: argparse.Namespace, timestamp: str) -> Path:
    if args.output:
        path = Path(args.output) / timestamp
    else:
        path = PROJECT_ROOT / "logs" / "c21_details_parts" / timestamp
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class RunStats:
    ok: int = 0
    not_found: int = 0
    errors: int = 0
    stopped_early: bool = False


def fetch_all(
    todo: Sequence[tuple[str, str]], writer: PartWriter, max_consecutive_errors: int, stats: RunStats
) -> None:
    """Fetch every listing in ``todo``; failed requests are counted, not recorded."""
    consecutive = 0
    for index, (property_id, url) in enumerate(todo, start=1):
        if index > 1:
            polite_pause()
        try:
            record = fetch_detail(property_id, url)
        except (RuntimeError, ValueError) as error:
            stats.errors += 1
            consecutive += 1
            print(f"  error {property_id}: {error}", file=sys.stderr)
            if consecutive >= max_consecutive_errors:
                print(f"Stopping: {consecutive} requests in a row failed.", file=sys.stderr)
                stats.stopped_early = True
                return
            continue
        consecutive = 0
        writer.add(record)
        if record.fetch_status == FETCH_NOT_FOUND:
            stats.not_found += 1
        else:
            stats.ok += 1
        if index % 100 == 0 or index == len(todo):
            print(
                f"  {index}/{len(todo)} listings "
                f"(ok {stats.ok}, not found {stats.not_found}, errors {stats.errors})"
            )


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    preflight(parser, args)

    started = perf_counter()
    timestamp = run_timestamp()
    print(f"C21 detail run {timestamp} started at {datetime.now():%Y-%m-%d %H:%M:%S}")

    with run_lock():
        if args.listing_url:
            todo = todo_from_urls(args.listing_url)
        else:
            todo = todo_from_snowflake(args.snowflake_connection, args.snowflake_role, args.snowflake_warehouse)
        if args.limit is not None:
            todo = todo[: args.limit]
        print(f"Listings to fetch: {len(todo)}")
        if not todo:
            print("Nothing to fetch: every known listing already has details.")
            return

        staging = _staging_dir(args, timestamp)
        writer = PartWriter(args, timestamp, staging)
        stats = RunStats()
        try:
            fetch_all(todo, writer, args.max_consecutive_errors, stats)
        except KeyboardInterrupt:
            print("Interrupted: saving what was fetched so far.", file=sys.stderr)
            stats.stopped_early = True
        finally:
            writer.flush()
            if not args.output:
                try:
                    staging.rmdir()
                except OSError:
                    pass

    print(
        f"Done: {writer.rows_written} records in {writer.parts} part(s) "
        f"(ok {stats.ok}, not found {stats.not_found}, errors {stats.errors})"
    )
    if stats.errors:
        print(f"{stats.errors} listing(s) failed and will be retried on the next run.")
    print(f"Total runtime: {perf_counter() - started:.0f} s")
    if not args.no_upload and writer.parts:
        print("Next: load the new files into Bronze (load_bronze_listings.sql) before the next detail run.")
    if stats.stopped_early:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
