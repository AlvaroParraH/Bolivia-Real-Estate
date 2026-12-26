"""Firmacasas listing details, fetched once per listing.

The site's own API answers ``/api/properties/property/<id>/`` with the full
listing: amenities, parking, coordinates, year built, dates and the photo
gallery. The same response holds the owner's and the creator's names, phones
and e-mails, the free-text description and the property-registry number
(``folio_number``), which can identify the owner. Only the fields named in
this module are kept: everything else is dropped before a record is built.

A listing the API no longer knows answers HTTP 404; it is recorded with
``fetch_status = 'not_found'`` so it is not requested again.
"""

from __future__ import annotations

import json
import random
import re
import time
from dataclasses import dataclass, fields
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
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
from firmacasas_scraper import CURRENCY_LABELS, PROPERTY_CATEGORY_LABELS, PROPERTY_TYPE_LABELS

API_URL = "https://firmacasas.com/api/properties/property/{listing_id}/"
LISTING_ID_RE = re.compile(r"/propiedad/(\d+)")
# Same pacing as the Firmacasas listing scraper, between two detail requests.
DEFAULT_MIN_DELAY_MS = 150
DEFAULT_MAX_DELAY_MS = 450


@dataclass(slots=True)
class FirmacasasListingDetail:
    insert_datetime: str
    property_id: str
    url: str
    fetch_status: str
    listing_id: int | None
    property_category: str | None
    operation: str | None
    property_state: int | None
    currency: str | None
    price: float | None
    has_offer: int | None
    offer_price: float | None
    city: str | None
    zone: str | None
    address: str | None
    latitude: float | None
    longitude: float | None
    total_area_m2: float | None
    built_m2: float | None
    year_built: int | None
    bedrooms: int | None
    bedrooms_suite: int | None
    bathrooms: int | None
    parking_spaces: int | None
    is_pre_sale: int | None
    is_exclusive: int | None
    project_name: str | None
    project_start_date: str | None
    project_delivery_date: str | None
    contract_end_date: str | None
    created_at: str | None
    approved_at: str | None
    updated_at: str | None
    features_json: str | None
    photo_count: int | None
    photo_urls: str | None


def listing_id_from_url(listing_url: str) -> int:
    """The numeric id in a listing URL such as https://firmacasas.com/propiedad/71331."""
    parts = urlsplit(listing_url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc.endswith("firmacasas.com"):
        raise ValueError(f"Not a firmacasas.com listing URL: {listing_url!r}")
    match = LISTING_ID_RE.search(parts.path)
    if not match:
        raise ValueError(f"No listing id in URL: {listing_url!r}")
    return int(match.group(1))


def _label(labels: dict[int, str], value: Any) -> str | None:
    number = to_int(value)
    if number is None:
        return None
    return labels.get(number, f"Unknown ({number})")


def _feature_names(features: Any) -> str | None:
    """Amenity names as a sorted JSON array; None when the field is missing."""
    if not isinstance(features, list):
        return None
    names = {clean_text(feature.get("name")) for feature in features if isinstance(feature, dict)}
    return json.dumps(sorted(name for name in names if name), ensure_ascii=False)


def _unsigned(url: str) -> str:
    """The URL without its query string.

    The API signs photo links for one hour (X-Amz-Expires=3600) and the
    signature carries the storage access-key id; the plain object URL is
    public and does not expire, so only that is kept.
    """
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _photo_urls(gallery: Any) -> list[str]:
    """Original photo URLs (without watermark or signature), the banner first, then in upload order."""
    if not isinstance(gallery, list):
        return []
    photos = [photo for photo in gallery if isinstance(photo, dict) and clean_text(photo.get("file"))]
    photos.sort(key=lambda photo: (not photo.get("is_banner"), to_int(photo.get("id")) or 0))
    return list(dict.fromkeys(_unsigned(clean_text(photo["file"])) for photo in photos))


def parse_detail(payload: dict, *, property_id: str, url: str, fetched_at: str) -> FirmacasasListingDetail:
    """Build a record from a listing's JSON, keeping only the allowed fields."""
    photos = _photo_urls(payload.get("gallery"))
    return FirmacasasListingDetail(
        insert_datetime=fetched_at,
        # The listing code (e.g. FVCA71331) is the id the listings table uses.
        property_id=clean_text(payload.get("code")) or property_id,
        url=url,
        fetch_status=FETCH_OK,
        listing_id=to_int(payload.get("id")),
        property_category=_label(PROPERTY_CATEGORY_LABELS, payload.get("property_category")),
        operation=_label(PROPERTY_TYPE_LABELS, payload.get("property_type")),
        property_state=to_int(payload.get("property_state")),
        currency=_label(CURRENCY_LABELS, payload.get("currency_type")),
        price=to_float(payload.get("price")),
        has_offer=to_flag(payload.get("hasOffer")),
        offer_price=to_float(payload.get("offerPrice")),
        city=clean_text(nested(payload, "zone", "city", "name")),
        zone=clean_text(nested(payload, "zone", "name")),
        address=clean_text(payload.get("address")),
        latitude=coordinate(payload.get("latitude"), 90),
        longitude=coordinate(payload.get("longitude"), 180),
        total_area_m2=to_float(payload.get("total_area")),
        built_m2=to_float(payload.get("built_surface")),
        year_built=to_int(payload.get("year_construction")),
        bedrooms=to_int(payload.get("bedrooms")),
        bedrooms_suite=to_int(payload.get("bedrooms_suite")),
        bathrooms=to_int(payload.get("bathrooms")),
        parking_spaces=to_int(payload.get("num_parking")),
        is_pre_sale=to_flag(payload.get("pre_sale")),
        is_exclusive=to_flag(payload.get("exclusivity")),
        project_name=clean_text(payload.get("project_name")),
        project_start_date=clean_text(payload.get("project_start_date")),
        project_delivery_date=clean_text(payload.get("project_delivery_date")),
        contract_end_date=clean_text(payload.get("contract_end_date")),
        created_at=clean_text(payload.get("created_at")),
        approved_at=clean_text(payload.get("approved_at")),
        updated_at=clean_text(payload.get("updated_at")),
        features_json=_feature_names(payload.get("features")),
        photo_count=len(photos),
        photo_urls=json.dumps(photos),
    )


def not_found_detail(*, property_id: str, url: str, fetched_at: str) -> FirmacasasListingDetail:
    """Record for a listing the API answers 404: only the identity and the status."""
    empty: dict[str, Any] = {field.name: None for field in fields(FirmacasasListingDetail)}
    empty.update(insert_datetime=fetched_at, property_id=property_id, url=url, fetch_status=FETCH_NOT_FOUND)
    return FirmacasasListingDetail(**empty)


def request_detail_json(listing_url: str) -> dict:
    """GET a listing's API record. Raises ``NotFound`` on 404, ``RuntimeError`` after the retries."""
    request_url = API_URL.format(listing_id=listing_id_from_url(listing_url))
    headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"}
    last_error: Exception | None = None
    for attempt in range(1, DEFAULT_REQUEST_RETRIES + 1):
        try:
            with urlopen(Request(request_url, headers=headers), timeout=DEFAULT_REQUEST_TIMEOUT) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict) or payload.get("id") is None:
                raise ValueError("response has no listing data")
            return payload
        except HTTPError as error:
            if error.code == 404:
                raise NotFound(listing_url) from None
            last_error = error
        except (URLError, TimeoutError, ValueError) as error:
            last_error = error
        if attempt < DEFAULT_REQUEST_RETRIES:
            time.sleep(DEFAULT_RETRY_WAIT_S * attempt)
    raise RuntimeError(f"Failed to fetch {request_url}: {last_error}")


def fetch_detail(property_id: str, listing_url: str) -> FirmacasasListingDetail:
    """Fetch and parse one listing; a 404 becomes a ``not_found`` record."""
    fetched_at = now_utc_iso()
    try:
        payload = request_detail_json(listing_url)
    except NotFound:
        return not_found_detail(property_id=property_id, url=listing_url, fetched_at=fetched_at)
    return parse_detail(payload, property_id=property_id, url=listing_url, fetched_at=fetched_at)


def polite_pause() -> None:
    time.sleep(random.randint(DEFAULT_MIN_DELAY_MS, DEFAULT_MAX_DELAY_MS) / 1000)
