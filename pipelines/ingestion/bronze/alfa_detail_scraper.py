"""ALFA listing details from its authorized public listing pages."""

from __future__ import annotations

import json
import random
import re
import time
import unicodedata
from dataclasses import dataclass, fields
from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from alfa_scraper import parse_number
from detail_common import (
    DEFAULT_REQUEST_TIMEOUT,
    FETCH_NOT_FOUND,
    FETCH_OK,
    NotFound,
    coordinate,
    now_utc_iso,
    to_float,
)

DEFAULT_REQUEST_RETRIES = 3
DEFAULT_RETRY_WAIT_S = 5.0
DEFAULT_MIN_DELAY_MS = 1000  # ALFA agreed to a 1-second minimum between page requests
DEFAULT_MAX_DELAY_MS = 1500
HONEYPOT_SLUGS = frozenset({"verificacion-catalogo-00", "exclusiva-sistema-ref-00"})
BASE_URL = "https://alfa.bo"
PHOTO_PATH_RE = re.compile(r"/propiedades/\d+/(?:imagens|fotos)/", re.IGNORECASE)
PRIVATE_TEXT_RE = re.compile(r"@|whatsapp|(?:\+?591[\s-]*)?[67]\d(?:[\s-]*\d){6,}", re.IGNORECASE)
LABELS = {
    "terreno": "land_m2",
    "superficie terreno": "land_m2",
    "superficie de terreno": "land_m2",
    "area de terreno": "land_m2",
    "area terreno": "land_m2",
    "construccion": "built_m2",
    "superficie construida": "built_m2",
    "area construida": "built_m2",
    "superficie util": "built_m2",
    "area total": "area_m2",
    "superficie total": "area_m2",
    "superficie": "area_m2",
    "subtipo inmueble": "property_subtype",
    "subtipo": "property_subtype",
    "piso / nivel": "floor_number",
    "piso": "floor_number",
    "nivel": "floor_number",
    "habitaciones": "bedrooms",
    "dormitorios": "bedrooms",
    "banos": "bathrooms",
    "medio bano": "half_bathrooms",
    "medios banos": "half_bathrooms",
    "bano de visitas": "half_bathrooms",
    "parqueos": "parking_spaces",
    "parqueo": "parking_spaces",
    "garajes": "parking_spaces",
    "garaje": "parking_spaces",
    "estacionamientos": "parking_spaces",
    "cocheras": "parking_spaces",
    "ano construccion": "year_built",
    "ano de construccion": "year_built",
    "estado conservacion": "condition",
    "estado de conservacion": "condition",
    "calidad construccion": "construction_quality",
    "calidad de construccion": "construction_quality",
    "fecha publicacion": "listed_on",
    "publicado": "listed_on",
    "ultima actualizacion": "updated_at",
    "actualizado": "updated_at",
}
DEPARTMENT_NAMES = {
    "chuquisaca": "Chuquisaca",
    "la paz": "La Paz",
    "cochabamba": "Cochabamba",
    "oruro": "Oruro",
    "potosi": "Potosí",
    "tarija": "Tarija",
    "santa cruz": "Santa Cruz",
    "beni": "Beni",
    "pando": "Pando",
}
PROPERTY_TYPES = (
    "Galpón o Industrial",
    "Local Comercial",
    "Departamento",
    "Terreno",
    "Oficina",
    "Casa",
    "Otro",
)


@dataclass(slots=True)
class AlfaListingDetail:
    insert_datetime: str
    property_id: str
    url: str
    fetch_status: str
    listing_code: str | None
    listing_status: str | None
    property_type: str | None
    property_subtype: str | None
    operation: str | None
    currency: str | None
    price_amount: float | None
    price_text: str | None
    department: str | None
    city: str | None
    zone: str | None
    address: str | None
    latitude: float | None
    longitude: float | None
    land_m2: float | None
    built_m2: float | None
    area_m2: float | None
    bedrooms: int | None
    bathrooms: int | None
    half_bathrooms: int | None
    parking_spaces: int | None
    floor_number: int | None
    year_built: int | None
    condition: str | None
    construction_quality: str | None
    listed_on: str | None
    updated_at: str | None
    features_json: str | None
    photo_count: int | None
    photo_urls: str | None


def property_id_from_url(listing_url: str) -> str:
    """Return the listing slug from a public ALFA property URL."""
    parts = urlsplit(listing_url.strip())
    if parts.scheme != "https" or parts.netloc.lower() not in {"alfa.bo", "www.alfa.bo"}:
        raise ValueError(f"Not an https alfa.bo listing URL: {listing_url!r}")
    prefix = "/propiedades/"
    slug = parts.path[len(prefix) :].strip("/") if parts.path.startswith(prefix) else ""
    if not slug or "/" in slug:
        raise ValueError(f"No listing slug in URL: {listing_url!r}")
    if slug in HONEYPOT_SLUGS:
        raise ValueError(f"Refusing ALFA verification/honeypot URL: {listing_url!r}")
    return slug


def _normalized(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).split())


def _public_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split()).strip()
    if not text or PRIVATE_TEXT_RE.search(text):
        return None
    return text


def _date_text(value: Any) -> str | None:
    text = _public_text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        for date_format in ("%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(text, date_format).date().isoformat()
            except ValueError:
                continue
        return text


def _jsonld_objects(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for child in value for item in _jsonld_objects(child)]
    if not isinstance(value, dict):
        return []
    result = [value]
    graph = value.get("@graph")
    if graph is not None:
        result.extend(_jsonld_objects(graph))
    return result


def _image_values(value: Any) -> list[str]:
    if isinstance(value, str):
        candidates = [value]
    elif isinstance(value, list):
        candidates = [url for item in value for url in _image_values(item)]
    elif isinstance(value, dict):
        candidates = [item for key in ("url", "contentUrl") if isinstance((item := value.get(key)), str)]
    else:
        candidates = []

    images: list[str] = []
    for candidate in candidates:
        parts = urlsplit(candidate)
        if (
            parts.scheme in {"http", "https"}
            and parts.hostname
            and (parts.hostname == "alfa.bo" or parts.hostname.endswith(".alfa.bo"))
            and PHOTO_PATH_RE.search(parts.path)
        ):
            images.append(candidate.split("?", 1)[0])
    return list(dict.fromkeys(images))


class _ListingHTMLParser(HTMLParser):
    """Collect structured page data and the labeled property-spec rows only."""

    _VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.jsonld: list[str] = []
        self.meta: dict[str, str] = {}
        self.canonical: str | None = None
        self.map_attrs: dict[str, str] = {}
        self.property_code: str | None = None
        self.breadcrumb_types: list[str] = []
        self.headings: list[str] = []
        self.specs: list[tuple[str, str]] = []
        self.features: set[str] = set()
        self.in_specs = False
        self.in_feature_list = False
        self.spec_row_depth: int | None = None
        self.spec_row_text: list[str] = []
        self.feature_item_depth: int | None = None
        self.feature_item_text: list[str] = []
        self.script_jsonld = False
        self.script_text: list[str] = []
        self.heading_tag: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value or "" for key, value in attrs}
        depth = len(self.stack) + 1
        if tag == "script":
            self.script_jsonld = values.get("type", "").lower() == "application/ld+json"
            self.script_text = []
        if tag == "link" and "canonical" in values.get("rel", "").lower().split():
            self.canonical = values.get("href") or None
        if tag == "meta":
            key = values.get("property") or values.get("name")
            if key:
                self.meta[key.lower()] = values.get("content", "")
        if values.get("id") == "single-property-map":
            self.map_attrs = values
        if values.get("id") == "property-contact-form":
            self.property_code = values.get("data-property-ref") or self.property_code
        if tag == "a":
            href = values.get("href", "")
            query = parse_qs(urlsplit(href).query)
            property_type = query.get("tipo_inmueble", [None])[0]
            if property_type:
                self.breadcrumb_types.append(property_type)
        if tag in {"h1", "h2", "h3", "h4"}:
            self.heading_tag = tag
        if tag == "div" and self.in_specs and self.spec_row_depth is None:
            class_names = set(values.get("class", "").split())
            if {"items-center", "justify-between"}.issubset(class_names):
                self.spec_row_depth = depth
                self.spec_row_text = []
        if tag == "li" and self.in_feature_list and self.feature_item_depth is None:
            self.feature_item_depth = depth
            self.feature_item_text = []
        if tag not in self._VOID_TAGS:
            self.stack.append(tag)

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split())
        if not text:
            return
        if self.script_jsonld:
            self.script_text.append(data)
        if self.heading_tag and self.heading_tag != "h4":
            # h4 headings are subsections ("Información General", "Seguridad y Control")
            # inside the specs block; any h1-h3 heading starts a new page section.
            normalized = _normalized(text)
            self.in_specs = normalized == "caracteristicas del inmueble"
            self.in_feature_list = normalized in {"amenidades", "equipamiento", "servicios", "caracteristicas adicionales"}
        if self.spec_row_depth is not None:
            self.spec_row_text.append(text)
        if self.feature_item_depth is not None:
            self.feature_item_text.append(text)
        if self.heading_tag and text:
            self.headings.append(text)

    def handle_endtag(self, tag: str) -> None:
        depth = len(self.stack)
        if tag == "script" and self.script_jsonld:
            self.jsonld.append("".join(self.script_text))
            self.script_jsonld = False
            self.script_text = []
        if tag == "li" and self.feature_item_depth == depth:
            value = _public_text(" ".join(self.feature_item_text))
            if value:
                self.features.add(value)
            self.feature_item_depth = None
            self.feature_item_text = []
        if tag == "div" and self.spec_row_depth == depth:
            parts = [part for part in self.spec_row_text if part]
            if len(parts) >= 2:
                self.specs.append((parts[0], " ".join(parts[1:])))
            elif len(parts) == 1:
                # A label with only a check icon is an amenity ("Ascensor", "Cámaras CCTV").
                value = _public_text(parts[0])
                if value:
                    self.features.add(value)
            self.spec_row_depth = None
            self.spec_row_text = []
        if tag in {"h1", "h2", "h3", "h4"}:
            self.heading_tag = None
        if tag in self.stack:
            while self.stack:
                current = self.stack.pop()
                if current == tag:
                    break


def _select_listing(objects: list[dict[str, Any]]) -> dict[str, Any] | None:
    for item in objects:
        types = item.get("@type", [])
        if isinstance(types, str):
            types = [types]
        if any(str(value).casefold() == "realestatelisting" for value in types):
            return item
    return next((item for item in objects if "offers" in item or "geo" in item or "address" in item), None)


def _offers(listing: dict[str, Any]) -> list[dict[str, Any]]:
    value = listing.get("offers")
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _department(value: Any) -> str | None:
    text = _public_text(value)
    return DEPARTMENT_NAMES.get(_normalized(text)) if text else None


def _property_type(parser: _ListingHTMLParser, listing: dict[str, Any], property_id: str) -> str | None:
    for candidate in [*parser.breadcrumb_types, listing.get("name"), property_id.replace("-", " ")]:
        normalized = _normalized(str(candidate or ""))
        for name in PROPERTY_TYPES:
            if _normalized(name) in normalized:
                return name
    return None


def _operation(offers: list[dict[str, Any]], headings: list[str]) -> str | None:
    for offer in offers:
        business_function = _normalized(str(offer.get("businessFunction", ""))).split("/")[-1].split("#")[-1]
        if business_function in {"sell", "sellproperty"}:
            return "Venta"
        if business_function in {"rent", "leaseout"}:
            return "Alquiler"
        category = _normalized(str(offer.get("category", "")))
        if "anticret" in category:
            return "Anticrético"
    for heading in headings:
        normalized = _normalized(heading)
        if "anticret" in normalized:
            return "Anticrético"
        if "alquiler" in normalized:
            return "Alquiler"
        if "venta" in normalized:
            return "Venta"
    return None


def _spec_values(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for label, value in pairs:
        key = LABELS.get(_normalized(label).rstrip(":"))
        if not key:
            continue
        if key in {"property_subtype", "condition", "construction_quality", "listed_on", "updated_at"}:
            values[key] = _date_text(value) if key in {"listed_on", "updated_at"} else _public_text(value)
            continue
        number = parse_number(value)
        if number is None or number <= 0:
            continue
        values[key] = int(number) if key in {"bedrooms", "bathrooms", "half_bathrooms", "parking_spaces", "floor_number", "year_built"} else number
    return values


def _features_json(listing: dict[str, Any], page_features: set[str]) -> str | None:
    features: set[str] = set(page_features)
    amenity_feature = listing.get("amenityFeature")
    if isinstance(amenity_feature, dict):
        amenity_feature = [amenity_feature]
    if isinstance(amenity_feature, list):
        for item in amenity_feature:
            if not isinstance(item, dict):
                continue
            value = item.get("value")
            if value is False or value == 0 or str(value).casefold() in {"false", "no"}:
                continue
            name = _public_text(item.get("name"))
            if name:
                features.add(name)
    if not features:
        return None
    return json.dumps(sorted(features, key=str.casefold), ensure_ascii=False)


def _not_found_page(parser: _ListingHTMLParser) -> bool:
    markers = ("404", "pagina no encontrada", "propiedad no encontrada", "inmueble no encontrado", "propiedad no disponible")
    return any(any(marker in _normalized(heading) for marker in markers) for heading in parser.headings)


def _empty_record(property_id: str, url: str, fetched_at: str, status: str) -> AlfaListingDetail:
    values: dict[str, Any] = {field.name: None for field in fields(AlfaListingDetail)}
    values.update(insert_datetime=fetched_at, property_id=property_id, url=url, fetch_status=status)
    return AlfaListingDetail(**values)


def parse_detail_html(page_html: str, *, property_id: str, url: str, fetched_at: str) -> AlfaListingDetail:
    """Parse an ALFA detail page's structured data and labeled property specifications."""
    expected_id = property_id_from_url(url)
    if property_id != expected_id:
        raise ValueError(f"Listing id {property_id!r} does not match URL id {expected_id!r}")
    parser = _ListingHTMLParser()
    parser.feed(page_html)
    parser.close()

    page_url = parser.canonical or parser.meta.get("og:url")
    if page_url:
        actual_id = property_id_from_url(page_url)
        if actual_id != property_id:
            raise ValueError(f"Saved page is for {actual_id!r}, expected {property_id!r}")
    if property_id in HONEYPOT_SLUGS:
        raise ValueError(f"Refusing ALFA verification/honeypot URL: {url!r}")

    objects: list[dict[str, Any]] = []
    for source in parser.jsonld:
        try:
            objects.extend(_jsonld_objects(json.loads(source)))
        except json.JSONDecodeError:
            continue
    listing = _select_listing(objects)
    if listing is None:
        if _not_found_page(parser):
            return _empty_record(property_id, url, fetched_at, FETCH_NOT_FOUND)
        raise ValueError("Saved page has no ALFA listing structured data")

    offers = _offers(listing)
    offer = offers[0] if offers else {}
    address_data = listing.get("address") if isinstance(listing.get("address"), dict) else {}
    geo_data = listing.get("geo") if isinstance(listing.get("geo"), dict) else {}
    map_lat = parser.map_attrs.get("data-lat")
    map_lon = parser.map_attrs.get("data-lng")
    latitude = coordinate(geo_data.get("latitude", map_lat), 90)
    longitude = coordinate(geo_data.get("longitude", map_lon), 180)
    if latitude is None or longitude is None:
        latitude = longitude = None

    price = to_float(offer.get("price"))
    if price is None:
        price = parse_number(str(offer.get("price", "")))
    currency_raw = _normalized(str(offer.get("priceCurrency", "")))
    currency = "USD" if currency_raw in {"usd", "$", "us$"} else "BOB" if currency_raw in {"bob", "bs", "bs."} else None
    operation = _operation(offers, parser.headings)
    price_text = None
    if price is not None and currency:
        symbol = "$" if currency == "USD" else "Bs"
        price_text = f"{operation}: {symbol} {price:g}" if operation else f"{symbol} {price:g}"

    location_parts = [part.strip() for part in parser.map_attrs.get("data-location", "").split(",") if part.strip()]
    city = _public_text(address_data.get("addressLocality"))
    department = _department(address_data.get("addressRegion"))
    # data-location is "street, zone, city, department"; shorter values have no zone.
    zone = _public_text(location_parts[-3]) if len(location_parts) >= 4 else None
    street = _public_text(address_data.get("streetAddress"))

    availability = str(offer.get("availability") or "").rstrip("/").split("/")[-1]
    listing_status = _public_text(availability)
    spec_values = _spec_values(parser.specs)
    photos = _image_values(listing.get("image"))
    if not photos and not (page_url and (price is not None or latitude is not None)):
        # A page without photos is accepted only when its own canonical URL names this
        # listing (checked above) and it shows a price or coordinates; otherwise it may
        # be a decoy or an error page.
        raise ValueError("ALFA listing page contains no structured listing photos")
    if price is None and not (city or department or latitude is not None or spec_values):
        raise ValueError("ALFA page has no recognizable listing details")

    return AlfaListingDetail(
        insert_datetime=fetched_at,
        property_id=property_id,
        url=url,
        fetch_status=FETCH_OK,
        listing_code=_public_text(parser.property_code),
        listing_status=listing_status,
        property_type=_property_type(parser, listing, property_id),
        property_subtype=spec_values.get("property_subtype"),
        operation=operation,
        currency=currency,
        price_amount=price,
        price_text=price_text,
        department=department,
        city=city,
        zone=zone,
        address=street,
        latitude=latitude,
        longitude=longitude,
        land_m2=spec_values.get("land_m2"),
        built_m2=spec_values.get("built_m2"),
        area_m2=spec_values.get("area_m2"),
        bedrooms=spec_values.get("bedrooms"),
        bathrooms=spec_values.get("bathrooms"),
        half_bathrooms=spec_values.get("half_bathrooms"),
        parking_spaces=spec_values.get("parking_spaces"),
        floor_number=spec_values.get("floor_number"),
        year_built=spec_values.get("year_built"),
        condition=spec_values.get("condition"),
        construction_quality=spec_values.get("construction_quality"),
        listed_on=_date_text(listing.get("datePosted")) or spec_values.get("listed_on"),
        updated_at=_date_text(listing.get("dateModified")) or spec_values.get("updated_at"),
        features_json=_features_json(listing, parser.features),
        photo_count=len(photos),
        photo_urls=json.dumps(photos, ensure_ascii=False) if photos else None,
    )


def not_found_detail(*, property_id: str, url: str, fetched_at: str) -> AlfaListingDetail:
    """Create a not-found row for an ALFA listing confirmed as unavailable."""
    return _empty_record(property_id, url, fetched_at, FETCH_NOT_FOUND)


def request_page_html(listing_url: str) -> str:
    """Fetch one authorized public listing page, retrying transient failures only."""
    property_id_from_url(listing_url)
    request = Request(
        listing_url,
        headers={
            "Accept": "text/html",
            "Accept-Language": "es-BO,es;q=0.9",
            "User-Agent": "BoliviaRealEstateResearch/1.0",
        },
    )
    last_error: Exception | None = None
    for attempt in range(1, DEFAULT_REQUEST_RETRIES + 1):
        try:
            with urlopen(request, timeout=DEFAULT_REQUEST_TIMEOUT) as response:
                return response.read().decode("utf-8", errors="replace")
        except HTTPError as error:
            if error.code == 404:
                raise NotFound(listing_url) from None
            if error.code in {401, 403}:
                raise RuntimeError(f"ALFA denied access to {listing_url} (HTTP {error.code}); stopping") from error
            last_error = error
            retry_after = error.headers.get("Retry-After", "") if error.headers else ""
            try:
                wait_s = max(DEFAULT_RETRY_WAIT_S * attempt, float(retry_after))
            except ValueError:
                wait_s = DEFAULT_RETRY_WAIT_S * attempt
        except (URLError, TimeoutError) as error:
            last_error = error
            wait_s = DEFAULT_RETRY_WAIT_S * attempt
        if attempt < DEFAULT_REQUEST_RETRIES:
            time.sleep(wait_s)
    raise RuntimeError(f"Failed to fetch {listing_url}: {last_error}") from last_error


def fetch_detail(property_id: str, listing_url: str) -> AlfaListingDetail:
    """Fetch and parse one ALFA page; HTTP 404 is recorded, other errors retry later."""
    fetched_at = now_utc_iso()
    try:
        page_html = request_page_html(listing_url)
    except NotFound:
        return not_found_detail(property_id=property_id, url=listing_url, fetched_at=fetched_at)
    return parse_detail_html(page_html, property_id=property_id, url=listing_url, fetched_at=fetched_at)


def polite_pause() -> None:
    """Wait at least the one second ALFA agreed to between page requests."""
    time.sleep(random.randint(DEFAULT_MIN_DELAY_MS, DEFAULT_MAX_DELAY_MS) / 1000)
