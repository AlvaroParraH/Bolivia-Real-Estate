"""Download C21 listing photos for finish-quality rating, resumably.

C21 Bolivia gave permission by email (December 2026) to process its listing images
for finish-quality rating (see pipelines/ingestion/bronze/README.md). Photos are
downloaded at the public size the site serves, kept under data/ (ignored by git) and
deleted after rating.

Everything is tracked in one manifest, data/finish_quality/c21/manifest.csv, with one
row per listing:

- download_status: pending -> done (all reachable photos saved) or failed (gave up
  after MAX_ATTEMPTS). A run stopped part-way (Ctrl+C, crash, sleep) leaves the
  current listing pending; the next run continues from it and reuses photos already
  on disk.
- rating_status: pending -> rated, set by the `status` command when the listing's
  folder holds a rating.json that is valid against the rubric's output contract.

Commands (run from the repo root):

    uv run --env-file .env python pipelines/finish_quality/download_c21_photos.py download
    uv run --env-file .env python pipelines/finish_quality/download_c21_photos.py status

`download` first adds any new active C21 apartments and houses from Snowflake to the
manifest (skip with --no-refresh), then downloads pending listings, La Paz first.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "pipelines/ingestion/bronze"))

RUBRIC = REPO / "rubrics/finish_quality/v2.yaml"
RUBRIC_VERSION = "v2"
OUT = REPO / "data/finish_quality/c21"
MANIFEST = OUT / "manifest.csv"
LISTINGS_DIR = OUT / "listings"

MAX_PHOTOS = 10
MAX_ATTEMPTS = 3
MIN_DELAY_S, MAX_DELAY_S = 0.3, 0.6
USER_AGENT = "BoliviaRealEstateResearch/1.0 (finish-quality rating, permitted by C21)"
FIRST_DEPARTMENT = "La Paz"

FIELDS = [
    "listing_key", "folder", "department", "property_type", "operation",
    "photo_count_on_listing", "photos_planned", "photos_saved", "photos_missing",
    "download_status", "download_attempts", "downloaded_at",
    "rating_status", "rated_at", "rater", "overall_level", "review_status",
    "added_at",
]

# Price is deliberately not selected: the rubric forbids it as a rating input.
QUERY = """
select
    l.listing_key, l.property_type, l.operation, l.department,
    d.municipality, d.condition, d.construction_quality, d.year_built, d.floor_type,
    d.kitchen, d.building_class, d.features, d.photo_urls, d.photo_count
from BOLIVIA_REAL_ESTATE.SILVER.INT_LISTING_LIFECYCLE as l
inner join BOLIVIA_REAL_ESTATE.SILVER.STG_C21__LISTING_DETAILS as d
    on d.listing_id = l.listing_id
where l.source = 'c21'
  and l.lifecycle_status = 'active'
  and l.property_type in ('departamento', 'casa')
  and d.photo_count > 0
"""


class Blocked(Exception):
    """The site refused us (403/429): stop the whole run instead of pressing on."""


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def safe(key: str) -> str:
    return key.replace(":", "__").replace("/", "_")


def spread(urls: list[str], k: int) -> list[str]:
    """Pick k photos spread evenly across the gallery (first and last included)."""
    if len(urls) <= k:
        return list(urls)
    idx = sorted({round(i * (len(urls) - 1) / (k - 1)) for i in range(k)})
    return [urls[i] for i in idx]


def sort_key(row: dict) -> tuple:
    return (row["department"] != FIRST_DEPARTMENT, row["department"] or "~", row["listing_key"])


def load_manifest(path: Path = MANIFEST) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return [{f: row.get(f, "") for f in FIELDS} for row in csv.DictReader(fh)]


RATING_FIELDS = ["rating_status", "rated_at", "rater", "overall_level", "review_status"]


def save_manifest(rows: list[dict], path: Path = MANIFEST, keep: list[str] | None = None) -> None:
    """Write atomically, so a crash mid-write never corrupts the manifest.

    `keep` names columns another command owns: their current values on disk win, so
    `download` and `status` can run at the same time without undoing each other.
    """
    if keep:
        on_disk = {r["listing_key"]: r for r in load_manifest(path)}
        for row in rows:
            if row["listing_key"] in on_disk:
                row.update({f: on_disk[row["listing_key"]][f] for f in keep})
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(sorted(rows, key=sort_key))
    os.replace(tmp, path)


def fetch_candidates() -> list[dict]:
    import detail_runner
    import run_c21_details

    args = detail_runner.build_parser(run_c21_details.SOURCE).parse_args(
        ["--snowflake-role", "REAL_ESTATE_DEV_TRANSFORMER"]
    )
    with detail_runner._connect(args) as conn, conn.cursor() as cur:
        cur.execute(QUERY)
        cols = [c[0].lower() for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def listing_json(c: dict, photos: list[dict]) -> dict:
    year = c["year_built"]
    return {
        "listing_key": c["listing_key"],
        "rubric": f"rubrics/finish_quality/{RUBRIC_VERSION}.yaml",
        "property_type": c["property_type"],
        "operation": c["operation"],
        "department": c["department"],
        "municipality": c["municipality"],
        "structured_fields": {
            "condition": c["condition"],
            "construction_quality": c["construction_quality"],
            "year_built": year if year and year >= 1900 else None,
            "floor_type": c["floor_type"],
            "kitchen": c["kitchen"],
            "building_class": c["building_class"],
            "amenities": json.loads(c["features"]) if c["features"] else None,
        },
        "photos": photos,
        "photo_count_on_listing": c["photo_count"],
    }


def refresh(rows: list[dict]) -> list[dict]:
    """Add new candidates to the manifest and write listing.json for pending ones."""
    known = {r["listing_key"]: r for r in rows}
    added = 0
    for c in fetch_candidates():
        urls = [u for u in json.loads(c["photo_urls"] or "[]") if isinstance(u, str)]
        planned = spread(urls, MAX_PHOTOS)
        if not planned:
            continue
        row = known.get(c["listing_key"])
        if row is None:
            row = {f: "" for f in FIELDS}
            row.update(
                listing_key=c["listing_key"], folder=safe(c["listing_key"]),
                department=c["department"] or "", property_type=c["property_type"],
                operation=c["operation"], download_status="pending",
                download_attempts="0", rating_status="pending", added_at=now(),
            )
            known[c["listing_key"]] = row
            added += 1
        if row["download_status"] == "done":
            continue  # keep the photo list the listing was downloaded with
        folder = LISTINGS_DIR / row["folder"]
        if (folder / "plan.json").exists():
            continue  # keep the plan, so photos already on disk keep matching their URLs
        row["photo_count_on_listing"] = str(c["photo_count"])
        row["photos_planned"] = str(len(planned))
        folder.mkdir(parents=True, exist_ok=True)
        photos = [{"file": f"photo_{i}.jpg", "source_url": u} for i, u in enumerate(planned, 1)]
        (folder / "plan.json").write_text(json.dumps(listing_json(c, photos), ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    print(f"Manifest: {len(known)} listings ({added} new)")
    return list(known.values())


MAX_REFUSED_IN_A_ROW = 20
_refused_in_a_row = 0


def fetch(url: str) -> bytes | None:
    """Return the photo bytes, or None when the photo is gone.

    The CDN's storage answers a deleted photo with HTTP 403 and an S3-style
    <Code>AccessDenied</Code> body (it does not reveal missing keys as 404), so that
    reply counts as missing. Any other 403, any 429, or MAX_REFUSED_IN_A_ROW refused
    photos in a row mean we are being turned away: raise Blocked and stop the run.
    """
    global _refused_in_a_row
    time.sleep(random.uniform(MIN_DELAY_S, MAX_DELAY_S))
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read()
    except urllib.error.HTTPError as error:
        if error.code in (404, 410):
            return None
        if error.code == 403 and b"<Code>AccessDenied</Code>" in error.read(2000):
            _refused_in_a_row += 1
            if _refused_in_a_row >= MAX_REFUSED_IN_A_ROW:
                raise Blocked(f"{_refused_in_a_row} photos refused in a row, last {url}") from error
            return None
        if error.code in (403, 429):
            raise Blocked(f"HTTP {error.code} on {url}") from error
        raise
    _refused_in_a_row = 0
    return data


def download_listing(row: dict) -> None:
    folder = LISTINGS_DIR / row["folder"]
    plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    saved, missing, errors = [], 0, 0
    for photo in plan["photos"]:
        target = folder / photo["file"]
        if not target.exists():
            try:
                data = fetch(photo["source_url"])
            except Blocked:
                raise
            except Exception as error:  # noqa: BLE001 - network hiccup; retried next attempt
                print(f"  photo error {row['listing_key']} {photo['file']}: {type(error).__name__}")
                errors += 1
                continue
            if data is None:
                missing += 1
                continue
            tmp = target.with_suffix(".part")
            tmp.write_bytes(data)
            os.replace(tmp, target)
        saved.append(photo)

    row["download_attempts"] = str(int(row["download_attempts"] or 0) + 1)
    row["photos_saved"], row["photos_missing"] = str(len(saved)), str(missing)
    if errors == 0:
        plan["photos"] = saved
        (folder / "listing.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        row["download_status"], row["downloaded_at"] = "done", now()
    elif int(row["download_attempts"]) >= MAX_ATTEMPTS:
        row["download_status"] = "failed"


def cmd_download(args: argparse.Namespace) -> int:
    rows = load_manifest()
    if not args.no_refresh:
        rows = refresh(rows)
        save_manifest(rows, keep=RATING_FIELDS)
    todo = [r for r in sorted(rows, key=sort_key) if r["download_status"] == "pending"]
    if args.department:
        todo = [r for r in todo if r["department"] == args.department]
    if args.limit:
        todo = todo[: args.limit]
    print(f"To download: {len(todo)} listings")
    started = time.monotonic()
    try:
        for n, row in enumerate(todo, 1):
            download_listing(row)
            save_manifest(rows, keep=RATING_FIELDS)  # after every listing, so a stop loses at most one listing
            if n % 25 == 0 or n == len(todo):
                rate = (time.monotonic() - started) / n
                print(f"  {n}/{len(todo)} listings, ~{(len(todo) - n) * rate / 60:.0f} min left", flush=True)
    except Blocked as error:
        save_manifest(rows, keep=RATING_FIELDS)
        print(f"Stopped: the site refused a request ({error}). Run again later to continue.")
        return 2
    except KeyboardInterrupt:
        save_manifest(rows, keep=RATING_FIELDS)
        print("Interrupted; progress saved. Run again to continue.")
        return 130
    print_counts(rows)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """Mark listings with a valid rating.json as rated, then print the counts."""
    import jsonschema
    import yaml

    schema = yaml.safe_load(RUBRIC.read_text(encoding="utf-8"))["output_contract"]["json_schema"]
    validator = jsonschema.Draft202012Validator(schema)
    rows = load_manifest()
    invalid = []
    for row in rows:
        path = LISTINGS_DIR / row["folder"] / "rating.json"
        if not path.exists():
            continue
        try:
            rating = json.loads(path.read_text(encoding="utf-8"))
            errors = list(validator.iter_errors(rating))
        except json.JSONDecodeError as error:
            errors = [error]
        if errors or rating.get("listing_key") != row["listing_key"]:
            invalid.append(row["listing_key"])
            row["rating_status"] = "invalid"
            continue
        if row["rating_status"] != "rated":
            row["rated_at"] = now()
        row.update(rating_status="rated", rater=rating["rater"],
                   overall_level=str(rating["overall_level"] or ""), review_status=rating["review_status"])
    save_manifest(rows, keep=[f for f in FIELDS if f not in RATING_FIELDS])
    print_counts(rows)
    if invalid:
        print(f"Invalid rating.json ({len(invalid)}), re-rate these: {', '.join(invalid[:20])}")
    return 0


def print_counts(rows: list[dict]) -> None:
    print("Download:", dict(Counter(r["download_status"] for r in rows)))
    print("Rating:  ", dict(Counter(r["rating_status"] for r in rows)))
    ready = [r for r in rows if r["download_status"] == "done" and r["rating_status"] != "rated"]
    by_dep = Counter(r["department"] for r in ready)
    print("Ready to rate by department:", dict(by_dep.most_common()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    d = sub.add_parser("download", help="add new listings and download pending photos")
    d.add_argument("--no-refresh", action="store_true", help="do not query Snowflake for new listings")
    d.add_argument("--department", help="only this department, e.g. 'La Paz'")
    d.add_argument("--limit", type=int, help="at most this many listings")
    d.set_defaults(func=cmd_download)
    s = sub.add_parser("status", help="record finished ratings and print progress")
    s.set_defaults(func=cmd_status)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
