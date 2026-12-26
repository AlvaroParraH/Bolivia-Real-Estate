"""Century 21 Bolivia listing details, fetched once per listing.

Each listing page answers ``<listing url>?json=true`` with the data the page is
built from (no browser needed; this also does not register a page visit).
The response holds the property data together with the agent's and the
office's names, phones and e-mails. Only the fields named in this module are
kept: everything else, including all personal data, is dropped before a
record is built.

Privacy rules taken from the listing itself:
- ``ocultarCalleInternet``: street and number are not kept.
- ``ocultarNumeroInternet``: the street number is not kept.
- ``ocultarMapaInternet``: coordinates are not kept.

A listing the site no longer knows answers HTTP 404; it is recorded with
``fetch_status = 'not_found'`` so it is not requested again.
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/149.0.0.0 Safari/537.36"
)
# Same pacing as the C21 listing scraper, between two detail requests.
DEFAULT_MIN_DELAY_MS = 200
DEFAULT_MAX_DELAY_MS = 600
DEFAULT_REQUEST_TIMEOUT = 60
DEFAULT_REQUEST_RETRIES = 3
DEFAULT_RETRY_WAIT_S = 2.0

FETCH_OK = "ok"
FETCH_NOT_FOUND = "not_found"

# Checklist entries (entity.caracteristicasJSON) that are not property features.
_EXCLUDED_FEATURES = frozenset({"matterport"})


@dataclass(slots=True)
class ListingDetail:
    insert_datetime: str
    property_id: str
    url: str
    fetch_status: str
    listing_status: str | None
    is_published: int | None
    property_category: str | None
    property_subtype: str | None
    operation: str | None
    department: str | None
    municipality: str | None
    street: str | None
    street_number: str | None
    latitude: float | None
    longitude: float | None
    land_m2: float | None
    built_m2: float | None
    garden_m2: float | None
    front_m: float | None
    depth_m: float | None
    bedrooms: int | None
    bathrooms: int | None
    half_bathrooms: int | None
    rooms: int | None
    parking_spaces: int | None
    floors_built: int | None
    floor_number: int | None
    elevators: int | None
    year_built: int | None
    construction_quality: str | None
    condition: str | None
    floor_type: str | None
    kitchen: str | None
    building_class: str | None
    land_shape: str | None
    land_use: str | None
    maintenance_fee: float | None
    days_on_site: int | None
    days_since_modified: int | None
    modified_at: str | None
    last_remodel_at: str | None
    features_json: str | None
    photo_count: int | None
    photo_urls: str | None


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def detail_json_url(listing_url: str) -> str:
    """The JSON address of a listing page: same path, query replaced by ``json=true``."""
    parts = urlsplit(listing_url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc.endswith("c21.com.bo"):
        raise ValueError(f"Not a c21.com.bo listing URL: {listing_url!r}")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "json=true", ""))


def _text(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = " ".join(str(value).split())
    return text or None


def _float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip().replace(",", ""))
    except ValueError:
        return None
    return number if number == number else None  # drop NaN


def _int(value: Any) -> int | None:
    number = _float(value)
    return None if number is None else int(round(number))


def _flag(value: Any) -> bool:
    """C21 sends hide flags as bool, 0/1 or '0'/'1'."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "si", "sí")
    return bool(value)


def _coordinate(value: Any, limit: float) -> float | None:
    number = _float(value)
    if number is None or number == 0 or abs(number) > limit:
        return None
    return number


def _date(value: Any) -> str | None:
    # Dates come as {"date": "2026-12-10 15:58:41.000000", "timezone": "UTC", ...}.
    if isinstance(value, dict):
        return _text(value.get("date"))
    return _text(value)


def _features_json(entity: dict) -> str | None:
    """Filled-in checklist entries as a JSON object; None when the listing has no checklist.

    Unticked boxes and empty values are left out, so ``{}`` means a checklist
    exists but nothing in it was filled in.
    """
    raw = entity.get("caracteristicasJSON")
    if not raw:
        return None
    try:
        campos = json.loads(raw).get("campos") if isinstance(raw, str) else raw.get("campos")
    except (ValueError, AttributeError):
        return None
    if not campos:
        return None
    features: dict[str, Any] = {}
    for campo in campos:
        if not isinstance(campo, dict):
            continue
        name = campo.get("nombre")
        value = campo.get("valor", campo.get("value"))
        if not name or name in _EXCLUDED_FEATURES or name in features:
            continue
        if value is None or value is False or (isinstance(value, str) and not value.strip()):
            continue
        features[name] = value.strip() if isinstance(value, str) else value
    return json.dumps(features, ensure_ascii=False, sort_keys=True)


def _photo_urls(fotos: Any) -> list[str]:
    """Full-size (1200x900) photo URLs in the order the listing shows them."""
    if not isinstance(fotos, list):
        return []
    ordered = sorted(
        (foto for foto in fotos if isinstance(foto, dict) and foto.get("large")),
        key=lambda foto: (_int(foto.get("orden")) is None, _int(foto.get("orden")) or 0),
    )
    return list(dict.fromkeys(str(foto["large"]).strip() for foto in ordered))


def parse_detail(payload: dict, *, property_id: str, url: str, fetched_at: str) -> ListingDetail:
    """Build a record from a listing's JSON, keeping only the allowed fields."""
    entity = payload.get("entity") if isinstance(payload.get("entity"), dict) else {}
    hide_street = _flag(entity.get("ocultarCalleInternet"))
    hide_number = hide_street or _flag(entity.get("ocultarNumeroInternet"))
    hide_map = _flag(entity.get("ocultarMapaInternet"))
    photos = _photo_urls(payload.get("fotos"))
    published = entity.get("enInternet")

    return ListingDetail(
        insert_datetime=fetched_at,
        property_id=property_id,
        url=url,
        fetch_status=FETCH_OK,
        listing_status=_text(entity.get("status")),
        is_published=None if published is None else int(_flag(published)),
        property_category=_text(entity.get("tipoPropiedad")),
        property_subtype=_text(entity.get("subtipoPropiedad")),
        operation=_text(entity.get("tipoOperacion")),
        department=_text(entity.get("estado")),
        municipality=_text(entity.get("municipio")),
        street=None if hide_street else _text(entity.get("calle")),
        street_number=None if hide_number else _text(entity.get("numero")),
        latitude=None if hide_map else _coordinate(entity.get("lat"), 90),
        longitude=None if hide_map else _coordinate(entity.get("lon"), 180),
        land_m2=_float(entity.get("m2T")),
        built_m2=_float(entity.get("m2C")),
        garden_m2=_float(entity.get("m2Jardin")),
        front_m=_float(entity.get("metrosFrente")),
        depth_m=_float(entity.get("metrosFondo")),
        bedrooms=_int(entity.get("recamaras")),
        bathrooms=_int(entity.get("banios")),
        half_bathrooms=_int(entity.get("mediosBanios")),
        rooms=_int(entity.get("ambientes")),
        parking_spaces=_int(entity.get("estacionamientos")),
        floors_built=_int(entity.get("nivelesConstruidos")),
        floor_number=_int(entity.get("pisoEnQueSeEncuentra")),
        elevators=_int(entity.get("numeroElevadores")),
        year_built=_int(entity.get("edad")),
        construction_quality=_text(entity.get("calidadConstruccion")),
        condition=_text(entity.get("edoConservacion")),
        floor_type=_text(entity.get("tipoPiso")),
        kitchen=_text(entity.get("cocina")),
        building_class=_text(entity.get("clasificacionEdificio")),
        land_shape=_text(entity.get("tipoTerreno")),
        land_use=_text(entity.get("usoSuelo")),
        maintenance_fee=_float(entity.get("cuotaMantenimiento")),
        days_on_site=_int(entity.get("dias")),
        days_since_modified=_int(entity.get("diasModificacion")),
        modified_at=_date(entity.get("fechaModificacion")),
        last_remodel_at=_date(entity.get("fechaUltimaRemodelacion")),
        features_json=_features_json(entity),
        photo_count=len(photos),
        photo_urls=json.dumps(photos),
    )


def not_found_detail(*, property_id: str, url: str, fetched_at: str) -> ListingDetail:
    """Record for a listing the site answers 404: only the identity and the status."""
    empty: dict[str, Any] = {field.name: None for field in fields(ListingDetail)}
    empty.update(insert_datetime=fetched_at, property_id=property_id, url=url, fetch_status=FETCH_NOT_FOUND)
    return ListingDetail(**empty)


class NotFound(Exception):
    """The site answered 404 for a listing."""


def request_detail_json(listing_url: str) -> dict:
    """GET a listing's JSON. Raises ``NotFound`` on 404, ``RuntimeError`` after the retries."""
    request_url = detail_json_url(listing_url)
    headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"}
    last_error: Exception | None = None
    for attempt in range(1, DEFAULT_REQUEST_RETRIES + 1):
        try:
            with urlopen(Request(request_url, headers=headers), timeout=DEFAULT_REQUEST_TIMEOUT) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("entity"), dict):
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


def fetch_detail(property_id: str, listing_url: str) -> ListingDetail:
    """Fetch and parse one listing; a 404 becomes a ``not_found`` record."""
    fetched_at = now_utc_iso()
    try:
        payload = request_detail_json(listing_url)
    except NotFound:
        return not_found_detail(property_id=property_id, url=listing_url, fetched_at=fetched_at)
    return parse_detail(payload, property_id=property_id, url=listing_url, fetched_at=fetched_at)


def polite_pause() -> None:
    time.sleep(random.randint(DEFAULT_MIN_DELAY_MS, DEFAULT_MAX_DELAY_MS) / 1000)
