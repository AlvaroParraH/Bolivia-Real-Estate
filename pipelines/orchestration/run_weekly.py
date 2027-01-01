"""Run the whole weekly update in order, stopping at the first step that fails.

    caffeinate -i uv run --env-file .env pipelines/orchestration/run_weekly.py

Steps: scrape the four agencies, load the files into Bronze, fetch the details of
new listings, re-check the Century 21 listings that left, and rebuild Silver and
Gold with dbt. The order matters: the details and the re-check read their to-do
lists from Bronze, so the new scrape must be loaded first.

Before scraping, a quick check makes sure Azure is configured and both Snowflake
roles can sign in, so a run does not fail after an hour for lack of a login.

If a step fails, fix it and continue with ``--from STEP``. Do not start again from
the top: that would scrape the same week twice, and a listing counts as removed
once it is missing from two scrapes.

dbt runs the version last deployed to Snowflake; this command does not deploy.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import re
import shlex
import shutil
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import IO, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[2]
BRONZE_SCRIPTS = ROOT / "pipelines" / "ingestion" / "bronze"
LOAD_SQL = ROOT / "infra" / "snowflake" / "migrations" / "bronze" / "pipelines" / "load_bronze_listings.sql"
LOGS = ROOT / "logs"
LOCK_FILE = LOGS / "weekly_run.lock"

DEFAULT_CONNECTION = "bolivia-real-estate-dev"
INGESTOR = "REAL_ESTATE_DEV_INGESTOR"
TRANSFORMER = "REAL_ESTATE_DEV_TRANSFORMER"
WAREHOUSE = "COMPUTE_WH"
DATABASE = "BOLIVIA_REAL_ESTATE"
DBT_PROJECT = "BOLIVIA_REAL_ESTATE_DBT"
SOURCES = ("c21", "remax", "firmacasas", "alfa")


@dataclass(frozen=True)
class Step:
    name: str
    title: str
    command: tuple[str, ...]
    success_pattern: str | None = None  # a line of the output must match it, besides exit code 0


def find_snow() -> str:
    """Path of the Snowflake CLI; uv installs it in ~/.local/bin, which is not always on PATH."""
    found = shutil.which("snow") or shutil.which("snow", path=str(Path.home() / ".local" / "bin"))
    if not found:
        raise RuntimeError("Snowflake CLI (snow) not found on PATH or in ~/.local/bin.")
    return found


def build_steps(snow: str, connection: str) -> list[Step]:
    def script(name: str, *args: str) -> tuple[str, ...]:
        return (sys.executable, str(BRONZE_SCRIPTS / name), *args)

    detail_args = ("--snowflake-connection", connection)
    steps = [Step(f"scrape_{s}", f"Scrape {s} search results", script(f"run_{s}.py")) for s in SOURCES]
    steps.append(
        Step(
            "load_bronze",
            "Load the new files into Bronze",
            (snow, "sql", "-c", connection, "--role", INGESTOR, "-f", str(LOAD_SQL)),
        )
    )
    steps += [
        Step(f"details_{s}", f"Fetch details of new {s} listings", script(f"run_{s}_details.py", *detail_args))
        for s in SOURCES
    ]
    steps.append(
        Step(
            "recheck_c21",
            "Re-check c21 listings that left",
            script("run_c21_details.py", "--recheck-gone", *detail_args),
        )
    )
    steps.append(
        Step(
            "dbt_build",
            "Rebuild and test Silver and Gold",
            # Connection options go before the project name; what follows it is passed to dbt.
            (
                snow, "dbt", "execute", "-c", connection, "--database", DATABASE, "--schema", "SILVER",
                "--role", TRANSFORMER, "--warehouse", WAREHOUSE, DBT_PROJECT, "build",
            ),
            # Warnings are fine (some tests only warn); a summary that mentions errors does not match.
            success_pattern=r"Finished 'build' (successfully|with \d+ warnings?) for target",
        )
    )
    return steps


def select_steps(steps: Sequence[Step], start: str | None, skip: Sequence[str]) -> list[Step]:
    names = [step.name for step in steps]
    first = names.index(start) if start else 0
    return [step for step in steps[first:] if step.name not in skip]


def preflight(steps: Sequence[Step], snow: str, connection: str) -> None:
    """Fail before any scraping when a later step could not run."""
    if any(step.name.startswith(("scrape_", "details_", "recheck_")) for step in steps):
        sys.path.insert(0, str(BRONZE_SCRIPTS))
        from azure_blob_uploader import check_azure_settings

        check_azure_settings(os.getenv("AZURE_STORAGE_CONTAINER", ""))
    roles = []
    if any(step.name.startswith(("load_", "details_", "recheck_")) for step in steps):
        roles.append(INGESTOR)
    if any(step.name == "dbt_build" for step in steps):
        roles.append(TRANSFORMER)
    for role in roles:
        # No warehouse needed: this only proves that the login and the role work.
        command = [snow, "sql", "-c", connection, "--role", role, "-q", "select current_role()"]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Snowflake sign-in as {role} did not finish within 3 minutes.") from None
        if result.returncode != 0 or role not in result.stdout:
            detail = (result.stderr or result.stdout).strip()[-600:]
            raise RuntimeError(f"Snowflake sign-in as {role} failed:\n{detail}")


@contextmanager
def run_lock(path: Path = LOCK_FILE) -> Iterator[None]:
    """One weekly run at a time. The system frees the lock even if the run is killed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another weekly run is active.") from None
        yield


def run_step(step: Step, log: IO[str]) -> bool:
    """Run one step, showing its output and keeping it in the log. True when it succeeded."""
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    found = step.success_pattern is None
    with subprocess.Popen(
        step.command, cwd=ROOT, env=env, text=True, errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    ) as process:
        assert process.stdout is not None
        for line in process.stdout:
            print(line, end="", flush=True)
            log.write(line)
            found = found or re.search(step.success_pattern, line) is not None
    log.flush()
    return process.returncode == 0 and found


def build_parser(names: Sequence[str]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Weekly update: scrape, load, details, re-check and dbt build, stopping at the first failure",
        epilog="Steps, in order: " + ", ".join(names),
    )
    parser.add_argument("--from", dest="start", choices=names, metavar="STEP", help="Continue from this step")
    parser.add_argument(
        "--skip", action="append", default=[], choices=names, metavar="STEP", help="Leave this step out (repeatable)"
    )
    parser.add_argument("--dry-run", action="store_true", help="Show the steps and commands without running anything")
    parser.add_argument(
        "--snowflake-connection",
        default=os.getenv("SNOWFLAKE_CONNECTION_NAME") or DEFAULT_CONNECTION,
        help=f"Snowflake CLI connection (default SNOWFLAKE_CONNECTION_NAME or {DEFAULT_CONNECTION})",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    names = [step.name for step in build_steps("snow", DEFAULT_CONNECTION)]
    args = build_parser(names).parse_args(argv)
    try:
        snow = "snow" if args.dry_run else find_snow()
        steps = select_steps(build_steps(snow, args.snowflake_connection), args.start, args.skip)
        if args.dry_run:
            for step in steps:
                print(f"{step.name:20} {step.title}\n    {shlex.join(step.command)}")
            return 0
        if not steps:
            print("Nothing to run.")
            return 0
        with run_lock():
            print("Checking Azure settings and Snowflake sign-in ...", flush=True)
            preflight(steps, snow, args.snowflake_connection)
            return _run(steps, args.skip)
    except RuntimeError as error:
        print(f"Cannot start: {error}", file=sys.stderr)
        return 1


def _run(steps: Sequence[Step], skip: Sequence[str]) -> int:
    log_path = LOGS / f"weekly_run_{datetime.now():%Y%m%d_%H%M%S}.log"
    done: list[str] = []
    with log_path.open("w", encoding="utf-8") as log:

        def say(text: str) -> None:
            print(text, flush=True)
            log.write(text + "\n")
            log.flush()

        for number, step in enumerate(steps, start=1):
            say(f"\n=== {number}/{len(steps)} {step.name}: {step.title} ({datetime.now():%H:%M:%S})")
            started = perf_counter()
            ok = run_step(step, log)
            minutes = (perf_counter() - started) / 60
            done.append(f"  {'ok    ' if ok else 'FAILED'} {step.name:20} {minutes:5.1f} min")
            if not ok:
                say("\nStopped:\n" + "\n".join(done))
                skipped = "".join(f" --skip {name}" for name in skip)
                say(f"Not run: {', '.join(s.name for s in steps[number:]) or 'none'}")
                say(f"Log: {log_path}")
                say(f"After fixing it, continue with: --from {step.name}{skipped}")
                return 1
        say("\nDone:\n" + "\n".join(done))
        say(f"Log: {log_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
