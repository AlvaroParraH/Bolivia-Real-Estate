"""Human-assisted ALFA listing details; no page content is read by this program."""

from __future__ import annotations

import random
import time
import webbrowser
from dataclasses import dataclass, fields
from datetime import date
from typing import Any, Callable
from urllib.parse import urlsplit

from detail_common import FETCH_NOT_FOUND, FETCH_OK, coordinate, now_utc_iso

DEFAULT_MIN_DELAY_MS = 1000
DEFAULT_MAX_DELAY_MS = 2000


@dataclass(slots=True)
class AlfaListingDetail:
    insert_datetime: str
    property_id: str
    url: str
    fetch_status: str
    address: str | None
    latitude: float | None
    longitude: float | None
    listed_on: str | None


def property_id_from_url(listing_url: str) -> str:
    """The listing slug used by RAW_ALFA_LISTINGS."""
    parts = urlsplit(listing_url.strip())
    if parts.scheme not in ("http", "https") or parts.netloc.lower() not in {"alfa.bo", "www.alfa.bo"}:
        raise ValueError(f"Not an alfa.bo listing URL: {listing_url!r}")
    prefix = "/propiedades/"
    slug = parts.path[len(prefix) :].strip("/") if parts.path.startswith(prefix) else ""
    if not slug or "/" in slug:
        raise ValueError(f"No listing slug in URL: {listing_url!r}")
    return slug


def _manual_coordinate(
    label: str,
    limit: float,
    prompt: Callable[[str], str],
    output: Callable[[str], None],
) -> float | None:
    while True:
        value = prompt(f"{label} (leave blank if not shown): ").strip()
        if not value:
            return None
        parsed = coordinate(value, limit)
        if parsed is not None:
            return parsed
        output(f"Enter a non-zero coordinate between {-limit} and {limit}, or leave it blank.")


def _manual_date(prompt: Callable[[str], str], output: Callable[[str], None]) -> str | None:
    while True:
        value = prompt("Listing date (YYYY-MM-DD; leave blank if not shown): ").strip()
        if not value:
            return None
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            output("Enter a valid date in YYYY-MM-DD format, or leave it blank.")


def not_found_detail(*, property_id: str, url: str, captured_at: str) -> AlfaListingDetail:
    """Record a listing only when the user confirms it is no longer available."""
    empty: dict[str, Any] = {field.name: None for field in fields(AlfaListingDetail)}
    empty.update(
        insert_datetime=captured_at,
        property_id=property_id,
        url=url,
        fetch_status=FETCH_NOT_FOUND,
    )
    return AlfaListingDetail(**empty)


def capture_detail(
    property_id: str,
    listing_url: str,
    *,
    prompt: Callable[[str], str] = input,
    output: Callable[[str], None] = print,
    open_page: Callable[..., bool] = webbrowser.open,
) -> AlfaListingDetail:
    """Open a listing visibly and ask the user to transcribe its public detail fields."""
    expected_id = property_id_from_url(listing_url)
    if property_id != expected_id:
        raise ValueError(f"Listing id {property_id!r} does not match URL id {expected_id!r}")

    captured_at = now_utc_iso()
    output(f"Opening listing in your browser: {listing_url}")
    if not open_page(listing_url, new=0, autoraise=True):
        raise RuntimeError("Could not open the listing in your default browser")

    while True:
        answer = prompt(
            "Is this the ALFA listing? [y=yes, n=clearly removed, s=skip/blocked]: "
        ).strip().lower()
        if answer in {"y", "yes"}:
            break
        if answer in {"n", "no"}:
            return not_found_detail(property_id=property_id, url=listing_url, captured_at=captured_at)
        if answer in {"s", "skip"}:
            raise RuntimeError("Manual capture skipped; this listing will be retried on the next run")
        output("Choose y, n, or s.")

    address = prompt("Public address as shown (leave blank if hidden): ").strip() or None
    latitude = _manual_coordinate("Latitude", 90, prompt, output)
    longitude = _manual_coordinate("Longitude", 180, prompt, output)
    listed_on = _manual_date(prompt, output)

    return AlfaListingDetail(
        insert_datetime=captured_at,
        property_id=property_id,
        url=listing_url,
        fetch_status=FETCH_OK,
        address=address,
        latitude=latitude,
        longitude=longitude,
        listed_on=listed_on,
    )


def polite_pause() -> None:
    """Keep a small gap between opening one listing and the next."""
    time.sleep(random.randint(DEFAULT_MIN_DELAY_MS, DEFAULT_MAX_DELAY_MS) / 1000)
