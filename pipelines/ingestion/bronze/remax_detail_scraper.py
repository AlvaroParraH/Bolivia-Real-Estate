"""RE/MAX Bolivia listing details, fetched once per listing.

A listing page (``https://remax.bo/propiedad/<slug>``) is server-rendered with
Inertia.js: the whole listing is a JSON object in the ``data-page`` attribute
of the page, so a plain request is enough (no browser). The same object holds
the agent's and the office's names, phones, e-mails and licence number, the
free-text descriptions and the property-registration number. Only the fields
named in this module are kept: everything else is dropped before a record is
built.

``location.show_addres_on_website`` (sic) is respected: when it is false the
coordinates are not kept.

A listing the site no longer knows answers HTTP 404; it is recorded with
``fetch_status = 'not_found'`` so it is not requested again.
"""

from __future__ import annotations

import html
import json
import random
import re
import time
from dataclasses import dataclass, fields
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from detail_common import (
    DEFAULT_REQUEST_RETRIES,
    DEFAULT_REQUEST_TIMEOUT,
    DEFAULT_RETRY_WAIT_S,
    DEFAULT_USER_AGENT,
    FETCH_NOT_FOUND,
    FETCH_OK,
    NotFound,
    clean_text,
    coordinate,
    nested,
    now_utc_iso,
    to_flag,
    to_float,
    to_int,
)

DATA_PAGE_RE = re.compile(r'data-page="([^"]*)"')
# Same pacing as the RE/MAX listing scraper, between two detail requests.
DEFAULT_MIN_DELAY_MS = 200
DEFAULT_MAX_DELAY_MS = 600


@dataclass(slots=True)
class RemaxListingDetail:
    insert_datetime: str
    property_id: str
    url: str
    fetch_status: str
    listing_id: int | None
    mls_id: str | None
    listing_status: str | None
    is_published: int | None
    operation: str | None
    contract_type: str | None
    property_subtype: str | None
    area_type: str | None
    city: str | None
    province: str | None
    zone: str | None
    latitude: float | None
    longitude: float | None
    bedrooms: int | None
    bathrooms: int | None
    price_amount: float | None
    price_usd: float | None
    price_bob: float | None
    exchange_rate: float | None
    is_price_hidden: int | None
    quality_score: int | None
    listed_on: str | None
    first_upload_on: str | None
    contract_end_on: str | None
    cancelled_on: str | None
    created_at: str | None
    updated_at: str | None
    features_json: str | None
    photo_count: int | None
    photo_urls: str | None


def property_id_from_url(listing_url: str) -> str:
    """The listing slug, which the RE/MAX listings table uses as its id."""
    parts = urlsplit(listing_url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc.endswith("remax.bo"):
        raise ValueError(f"Not a remax.bo listing URL: {listing_url!r}")
    prefix = "/propiedad/"
    slug = parts.path[len(prefix) :].strip("/") if parts.path.startswith(prefix) else ""
    if not slug or "/" in slug:
        raise ValueError(f"No listing slug in URL: {listing_url!r}")
    return slug


def extract_listing(page_html: str) -> dict:
    """The listing object from a page's ``data-page`` attribute."""
    match = DATA_PAGE_RE.search(page_html)
    if not match:
        raise ValueError("page has no data-page attribute")
    listing = nested(json.loads(html.unescape(match.group(1))), "props", "listing")
    if not isinstance(listing, dict) or listing.get("id") is None:
        raise ValueError("page has no listing data")
    return listing


def _feature_names(features: Any) -> str | None:
    """Amenity names as a sorted JSON array; None when the field is missing."""
    if not isinstance(features, list):
        return None
    names = {clean_text(feature.get("name")) for feature in features if isinstance(feature, dict)}
    return json.dumps(sorted(name for name in names if name), ensure_ascii=False)


def _photo_urls(multimedias: Any) -> list[str]:
    """Large photo URLs in the order the listing shows them."""
    if not isinstance(multimedias, list):
        return []
    urls = (
        clean_text(item.get("large_url")) or clean_text(item.get("link"))
        for item in multimedias
        if isinstance(item, dict)
    )
    return list(dict.fromkeys(url for url in urls if url and url.startswith("http")))


def parse_detail(listing: dict, *, property_id: str, url: str, fetched_at: str) -> RemaxListingDetail:
    """Build a record from a page's listing object, keeping only the allowed fields."""
    location = listing.get("location") if isinstance(listing.get("location"), dict) else {}
    show_map = location.get("show_addres_on_website", location.get("show_address_on_website"))
    hide_map = show_map is not None and not to_flag(show_map)
    info = listing.get("listing_information") if isinstance(listing.get("listing_information"), dict) else {}
    prices = listing.get("prices") if isinstance(listing.get("prices"), dict) else {}
    photos = _photo_urls(listing.get("multimedias"))

    return RemaxListingDetail(
        insert_datetime=fetched_at,
        property_id=property_id,
        url=url,
        fetch_status=FETCH_OK,
        listing_id=to_int(listing.get("id")),
        mls_id=clean_text(listing.get("MLSID")),
        listing_status=clean_text(nested(listing, "status_listing", "name")),
        is_published=to_flag(listing.get("is_published")),
        operation=clean_text(nested(listing, "transaction_type", "name")),
        contract_type=clean_text(nested(listing, "contract_type", "name")),
        property_subtype=clean_text(nested(info, "subtype_property", "name")),
        area_type=clean_text(nested(listing, "area", "name")),
        city=clean_text(nested(location, "city", "name")),
        province=clean_text(nested(location, "city", "province", "name")),
        zone=clean_text(nested(location, "zone", "name")),
        latitude=None if hide_map else coordinate(location.get("latitude"), 90),
        longitude=None if hide_map else coordinate(location.get("longitude"), 180),
        bedrooms=to_int(info.get("number_bedrooms")),
        bathrooms=to_int(info.get("number_bathrooms")),
        price_amount=to_float(prices.get("amount")),
        price_usd=to_float(prices.get("price_in_dollars")),
        price_bob=to_float(prices.get("price_in_bolivianos")),
        exchange_rate=to_float(prices.get("exchange_rate_amount")),
        is_price_hidden=to_flag(listing.get("hidden_price")),
        quality_score=to_int(listing.get("quality_score")),
        listed_on=clean_text(listing.get("date_of_listing")),
        first_upload_on=clean_text(listing.get("first_upload_date")),
        contract_end_on=clean_text(listing.get("contract_end_date")),
        cancelled_on=clean_text(listing.get("cancellation_date")),
        created_at=clean_text(listing.get("created_at")),
        updated_at=clean_text(listing.get("updated_at")),
        features_json=_feature_names(listing.get("features")),
        photo_count=len(photos),
        photo_urls=json.dumps(photos),
    )


def not_found_detail(*, property_id: str, url: str, fetched_at: str) -> RemaxListingDetail:
    """Record for a listing the site answers 404: only the identity and the status."""
    empty: dict[str, Any] = {field.name: None for field in fields(RemaxListingDetail)}
    empty.update(insert_datetime=fetched_at, property_id=property_id, url=url, fetch_status=FETCH_NOT_FOUND)
    return RemaxListingDetail(**empty)


def request_listing(listing_url: str) -> dict:
    """GET a listing page and return its listing object.

    Raises ``NotFound`` on 404 and ``RuntimeError`` after the retries.
    """
    property_id_from_url(listing_url)  # validates the URL
    headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "text/html"}
    last_error: Exception | None = None
    for attempt in range(1, DEFAULT_REQUEST_RETRIES + 1):
        try:
            with urlopen(Request(listing_url.strip(), headers=headers), timeout=DEFAULT_REQUEST_TIMEOUT) as response:
                return extract_listing(response.read().decode("utf-8"))
        except HTTPError as error:
            if error.code == 404:
                raise NotFound(listing_url) from None
            last_error = error
        except (URLError, TimeoutError, ValueError) as error:
            last_error = error
        if attempt < DEFAULT_REQUEST_RETRIES:
            time.sleep(DEFAULT_RETRY_WAIT_S * attempt)
    raise RuntimeError(f"Failed to fetch {listing_url}: {last_error}")


def fetch_detail(property_id: str, listing_url: str) -> RemaxListingDetail:
    """Fetch and parse one listing; a 404 becomes a ``not_found`` record."""
    fetched_at = now_utc_iso()
    try:
        listing = request_listing(listing_url)
    except NotFound:
        return not_found_detail(property_id=property_id, url=listing_url, fetched_at=fetched_at)
    return parse_detail(listing, property_id=property_id, url=listing_url, fetched_at=fetched_at)


def polite_pause() -> None:
    time.sleep(random.randint(DEFAULT_MIN_DELAY_MS, DEFAULT_MAX_DELAY_MS) / 1000)
