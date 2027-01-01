"""Shared runner for the listing-detail scrapers: fetch each listing once, upload, load.

Which listings: every listing id in the source's Bronze listings table (any
batch) that has no row yet in its Bronze details table. One Snowflake query
builds that list, so a listing is requested once and never again.

Exception: ``--recheck-gone``, for sources that keep a page's final status after
the listing leaves (C21). It fetches again the listings missing from the latest
scrape whose last known status is not final, at most once per scrape. The new
rows are added to the same Bronze table; the first ones stay.

Flow of a run:
1. Build the to-do list (or take ``--listing-url`` values).
2. Fetch each listing, pausing between requests. A 404 is recorded as
   ``not_found`` and never retried; other failures are not recorded, so those
   listings are retried on the next run.
3. Write the records in Parquet parts (default 500 listings each) and upload
   each part to ``<container>/<source>_details/<timestamp>/`` when it is full.
4. Load the new files into the Bronze details table with the source's COPY
   statement from load_bronze_listings.sql (skip with ``--no-load``). Loading
   at once keeps the next run's to-do list right: files that are uploaded but
   not loaded would be fetched again.

A lock file per source prevents two runs of the same source at the same time.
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
from typing import Any, Callable, Iterator, Sequence

from azure_blob_uploader import check_azure_settings, upload_files_to_azure_blob
from detail_common import FETCH_NOT_FOUND
from parquet_export import write_parquet
from publish import PROJECT_ROOT, log_line, run_timestamp

DEFAULT_CONNECTION = "bolivia-real-estate-dev"
DEFAULT_ROLE = "REAL_ESTATE_DEV_INGESTOR"
DEFAULT_WAREHOUSE = "COMPUTE_WH"
DEFAULT_PART_SIZE = 500
DEFAULT_MAX_CONSECUTIVE_ERRORS = 20
BRONZE = "BOLIVIA_REAL_ESTATE.BRONZE"
LOAD_SQL_FILE = PROJECT_ROOT / "infra" / "snowflake" / "migrations" / "bronze" / "pipelines" / "load_bronze_listings.sql"


@dataclass(frozen=True)
class DetailSource:
    """What differs between the detail scrapers."""

    name: str  # short name, e.g. "remax"
    label: str  # for messages, e.g. "RE/MAX"
    listings_table: str  # Bronze listings table, e.g. "RAW_REMAX_LISTINGS"
    details_table: str  # Bronze details table, e.g. "RAW_REMAX_LISTING_DETAILS"
    fetch: Callable[[str, str], Any]  # (property_id, url) -> record dataclass
    pause: Callable[[], None]  # wait between two requests
    property_id_from_url: Callable[[str], str]  # for --listing-url
    final_statuses: tuple[str, ...] = ()  # listing statuses that no longer change; enables --recheck-gone

    @property
    def folder(self) -> str:
        """Blob folder, lock and staging name, e.g. ``remax_details``."""
        return f"{self.name}_details"

    @property
    def file_stem(self) -> str:
        return f"{self.name}_listing_details"

    @property
    def lock_file(self) -> Path:
        return PROJECT_ROOT / "logs" / f"{self.folder}.lock"

    def todo_sql(self) -> str:
        """One row per listing id never fetched before; the most recent URL wins when it changed."""
        return f"""
select listings.property_id, max_by(listings.url, listings.insert_datetime) as url
from {BRONZE}.{self.listings_table} as listings
where listings.property_id is not null
  and listings.url is not null
  and not exists (
    select 1
    from {BRONZE}.{self.details_table} as details
    where details.property_id = listings.property_id
  )
group by listings.property_id
order by listings.property_id
"""

    def recheck_sql(self) -> str:
        """Listings missing from the latest scrape whose last check found the page without a final status."""
        if not self.final_statuses:
            raise ValueError(f"{self.label} has no final statuses to re-check")
        final = ", ".join("'" + status.replace("'", "''") + "'" for status in self.final_statuses)
        return f"""
with listings as (
  select property_id, max_by(url, insert_datetime) as url, max(_batch_id) as last_batch_id
  from {BRONZE}.{self.listings_table}
  where property_id is not null and url is not null
  group by property_id
),
latest_scrape as (
  select _batch_id as batch_id, min(insert_datetime) as started_at
  from {BRONZE}.{self.listings_table}
  group by _batch_id
  qualify row_number() over (order by _batch_id desc) = 1
),
last_check as (
  select property_id, fetch_status, listing_status, insert_datetime as checked_at
  from {BRONZE}.{self.details_table}
  qualify row_number() over (partition by property_id order by insert_datetime desc) = 1
)
select listings.property_id, listings.url
from listings
cross join latest_scrape
inner join last_check on last_check.property_id = listings.property_id
where listings.last_batch_id < latest_scrape.batch_id
  and last_check.checked_at < latest_scrape.started_at
  and last_check.fetch_status = 'ok'
  and coalesce(last_check.listing_status, '') not in ({final})
order by listings.property_id
"""

    def copy_sql(self, load_sql_file: Path = LOAD_SQL_FILE) -> str:
        """This source's COPY INTO statement, taken from load_bronze_listings.sql."""
        text = load_sql_file.read_text(encoding="utf-8")
        pattern = re.compile(
            rf"COPY INTO {re.escape(BRONZE)}\.{re.escape(self.details_table)} \(.*?ON_ERROR = ABORT_STATEMENT;",
            re.DOTALL,
        )
        match = pattern.search(text)
        if not match:
            raise RuntimeError(f"No COPY INTO {self.details_table} in {load_sql_file}")
        return match.group(0)


def build_parser(source: DetailSource) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=f"Fetch {source.label} listing details (once per listing), upload them to Azure Blob "
        "and load them into Bronze"
    )
    parser.add_argument(
        "--listing-url",
        action="append",
        default=None,
        help="Fetch only this listing page (repeatable); skips the Snowflake to-do query",
    )
    if source.final_statuses:
        parser.add_argument(
            "--recheck-gone",
            action="store_true",
            help="Instead of new listings, fetch again those missing from the latest scrape whose last known "
            f"status is not final ({', '.join(source.final_statuses)})",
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
        help="Snowflake CLI connection name for the to-do query and the load "
        f"(default SNOWFLAKE_CONNECTION_NAME or {DEFAULT_CONNECTION})",
    )
    parser.add_argument(
        "--snowflake-role", default=DEFAULT_ROLE, help=f"Role for the to-do query and the load (default {DEFAULT_ROLE})"
    )
    parser.add_argument(
        "--snowflake-warehouse",
        default=DEFAULT_WAREHOUSE,
        help=f"Warehouse for the to-do query and the load (default {DEFAULT_WAREHOUSE})",
    )
    parser.add_argument(
        "--output", default=None, help="Also keep the files locally in OUTPUT/<timestamp>/ (default: not kept)"
    )
    parser.add_argument("--no-upload", action="store_true", help="Skip the Azure upload (requires --output)")
    parser.add_argument(
        "--no-load",
        action="store_true",
        help="Upload but do not load into Bronze; run load_bronze_listings.sql before the next detail run",
    )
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
    if getattr(args, "recheck_gone", False) and args.listing_url:
        parser.error("--recheck-gone builds its own list; do not combine it with --listing-url")
    if args.no_upload:
        if not args.output:
            parser.error("--no-upload requires --output, otherwise the files would be discarded")
        return
    try:
        check_azure_settings(_container_name(args))
    except RuntimeError as error:
        parser.error(f"{error} (or pass --no-upload --output DIR for a local-only run)")


def todo_from_urls(source: DetailSource, urls: Sequence[str]) -> list[tuple[str, str]]:
    """(property_id, url) pairs for explicit URLs, one per listing id."""
    pairs: dict[str, str] = {}
    for url in urls:
        pairs.setdefault(source.property_id_from_url(url), url.strip())
    return list(pairs.items())


def _connect(args: argparse.Namespace) -> Any:
    import snowflake.connector  # imported here so the parser and tests do not need it

    return snowflake.connector.connect(
        connection_name=args.snowflake_connection, role=args.snowflake_role, warehouse=args.snowflake_warehouse
    )


def todo_from_snowflake(source: DetailSource, args: argparse.Namespace) -> list[tuple[str, str]]:
    with _connect(args) as conn, conn.cursor() as cursor:
        cursor.execute(source.recheck_sql() if getattr(args, "recheck_gone", False) else source.todo_sql())
        return [(str(property_id), str(url)) for property_id, url in cursor.fetchall()]


@dataclass
class LoadResult:
    files_loaded: int = 0
    rows_loaded: int = 0
    files_failed: int = 0


def load_into_bronze(source: DetailSource, args: argparse.Namespace) -> LoadResult:
    """Run the source's COPY INTO; files loaded before are skipped by Snowflake."""
    result = LoadResult()
    with _connect(args) as conn, conn.cursor() as cursor:
        cursor.execute(source.copy_sql())
        columns = [column[0].lower() for column in cursor.description]
        for row in cursor.fetchall():
            values = dict(zip(columns, row))
            if "status" not in values:  # "Copy executed with 0 files processed."
                continue
            if values["status"] == "LOADED":
                result.files_loaded += 1
                result.rows_loaded += int(values.get("rows_loaded") or 0)
            else:
                result.files_failed += 1
                print(f"  load failed for {values.get('file')}: {values.get('first_error')}", file=sys.stderr)
    return result


@contextmanager
def run_lock(source: DetailSource, path: Path | None = None) -> Iterator[None]:
    """Refuse to start while another run of the same source holds the lock."""
    path = path or source.lock_file
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise SystemExit(
            f"Another {source.label} detail run seems to be active (lock file {path}). "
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

    def __init__(self, source: DetailSource, args: argparse.Namespace, timestamp: str, staging: Path) -> None:
        self.source = source
        self.args = args
        self.timestamp = timestamp
        self.staging = staging
        self.prefix = f"{source.folder}/{timestamp}"
        self.pending: list[Any] = []
        self.parts = 0
        self.rows_written = 0

    def add(self, record: Any) -> None:
        self.pending.append(record)
        if len(self.pending) >= self.args.part_size:
            self.flush()

    def flush(self) -> None:
        if not self.pending:
            return
        self.parts += 1
        path = self.staging / f"{self.source.file_stem}_{self.timestamp}_part{self.parts:04d}.parquet"
        write_parquet(self.pending, path)
        log_line(f"{self.timestamp}\tsource={self.source.folder}\trows={len(self.pending)}\tfile={path.name}")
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


def _staging_dir(source: DetailSource, args: argparse.Namespace, timestamp: str) -> Path:
    if args.output:
        path = Path(args.output) / timestamp
    else:
        path = PROJECT_ROOT / "logs" / f"{source.folder}_parts" / timestamp
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class RunStats:
    ok: int = 0
    not_found: int = 0
    errors: int = 0
    stopped_early: bool = False


def fetch_all(
    source: DetailSource,
    todo: Sequence[tuple[str, str]],
    writer: PartWriter,
    max_consecutive_errors: int,
    stats: RunStats,
) -> None:
    """Fetch every listing in ``todo``; failed requests are counted, not recorded."""
    consecutive = 0
    for index, (property_id, url) in enumerate(todo, start=1):
        if index > 1:
            source.pause()
        try:
            record = source.fetch(property_id, url)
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


def main(source: DetailSource, argv: Sequence[str] | None = None) -> None:
    parser = build_parser(source)
    args = parser.parse_args(argv)
    preflight(parser, args)

    started = perf_counter()
    timestamp = run_timestamp()
    print(f"{source.label} detail run {timestamp} started at {datetime.now():%Y-%m-%d %H:%M:%S}")

    with run_lock(source):
        if args.listing_url:
            todo = todo_from_urls(source, args.listing_url)
        else:
            todo = todo_from_snowflake(source, args)
        if args.limit is not None:
            todo = todo[: args.limit]
        print(f"Listings to fetch: {len(todo)}")
        if not todo:
            if getattr(args, "recheck_gone", False):
                print("Nothing to re-check: every listing that left has a final status or was checked since the scrape.")
            else:
                print("Nothing to fetch: every known listing already has details.")
            return

        staging = _staging_dir(source, args, timestamp)
        writer = PartWriter(source, args, timestamp, staging)
        stats = RunStats()
        try:
            fetch_all(source, todo, writer, args.max_consecutive_errors, stats)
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

        load_failed = False
        if writer.parts and not args.no_upload:
            if args.no_load:
                print("Next: load the new files into Bronze (load_bronze_listings.sql) before the next detail run.")
            else:
                print(f"Loading into {BRONZE}.{source.details_table} ...")
                try:
                    result = load_into_bronze(source, args)
                except Exception as error:  # the files are safe in Blob; report and let the user rerun the load
                    print(f"Load failed: {error}", file=sys.stderr)
                    load_failed = True
                else:
                    print(f"Loaded {result.rows_loaded} rows from {result.files_loaded} file(s).")
                    load_failed = result.files_failed > 0
                if load_failed:
                    print(
                        "The files are in Azure Blob. Load them with load_bronze_listings.sql "
                        "before the next detail run.",
                        file=sys.stderr,
                    )

    print(f"Total runtime: {perf_counter() - started:.0f} s")
    if stats.stopped_early or load_failed:
        raise SystemExit(1)
