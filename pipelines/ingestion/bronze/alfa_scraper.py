"""Scraper for ALFA Inmobiliaria (https://alfa.bo) listings.

The site is server-rendered (Astro). With a filter active, /propiedades shows a
paginated grid of 12 listing cards per page and a results indicator such as
"5105 propiedades encontradas". The scraper runs one search per property type
(tipo_inmueble_id), which labels every listing with a reliable type and gives a
site-reported total per search for the completeness check.

Only public listing pages are read. robots.txt disallows /api/ (not used) and is
checked before crawling; requests are spaced by a random 1-2 s delay.
"""

from __future__ import annotations

import json
import random
import re
import time
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

import pandas as pd

from completeness import DEFAULT_COMPLETENESS_TOLERANCE, build_record

BASE_URL = "https://alfa.bo"
SEARCH_URL = f"{BASE_URL}/propiedades"
ROBOTS_URL = f"{BASE_URL}/robots.txt"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/149.0.0.0 Safari/537.36"
)
DEFAULT_REQUEST_RETRIES = 3
DEFAULT_REQUEST_TIMEOUT = 30
DEFAULT_MIN_DELAY_MS = 1000
DEFAULT_MAX_DELAY_MS = 2000
RESULTS_PER_PAGE = 12
DEFAULT_MAX_PAGES = 400

# Values of the site's "Tipo Inmueble" filter (tipo_inmueble_id).
PROPERTY_TYPES = {
    1: "Departamento",
    2: "Casa",
    3: "Terreno",
    4: "Oficina",
    5: "Local Comercial",
    6: "Galpón o Industrial",
    7: "Otro",
}
DEFAULT_TYPE_IDS = tuple(PROPERTY_TYPES)

# Markers around the filtered results grid ("CASO 2" view of the page).
GRID_START_MARKER = "<!-- Grid de Propiedades Filtradas -->"
GRID_END_MARKER = "<!-- Paginación -->"
TOTAL_RE = re.compile(r"([\d.,]+)\s+propiedades?\s+encontradas?", re.IGNORECASE)
ARTICLE_RE = re.compile(r"<article\b.*?</article>", re.DOTALL)
HREF_RE = re.compile(r'href="/propiedades/([^"/?#]+)"')
IMG_RE = re.compile(r'<img\b[^>]*\bsrc="([^"]+)"')
TAG_RE = re.compile(r"<[^>]+>")
# Pagination hrefs are HTML-escaped: '/propiedades?tipo_inmueble_id=1&amp;page=174'.
PAGE_LINK_RE = re.compile(r"\bpage=(\d+)")
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
THOUSANDS_RE = re.compile(r"^\d{1,3}([.,])\d{3}(?:\1\d{3})*$")

TRANSACTION_TYPES = ("Venta", "Alquiler", "Anticrético")
CURRENCY_LABELS = {"Bs": "BOB", "Bs.": "BOB", "$": "USD", "$us": "USD", "US$": "USD", "USD": "USD"}


@dataclass(slots=True)
class Listing:
    insert_datetime: str
    city: str
    property_id: str
    property_type: str
    transaction_type: str | None
    title: str
    location: str
    area_m2: float | None
    bedrooms: int | None
    bathrooms: int | None
    price_text: str
    price_amount: float | None
    currency: str | None
    url: str
    thumbnail_url: str | None


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(unescape(value).split())


def slugify(value: str) -> str:
    """'Potosí' -> 'potosi', 'Santa Cruz' -> 'santa-cruz'."""
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value.lower()).strip("-")
    return slug or "unknown"


def parse_number(text: str | None) -> float | None:
    """Parse a number shown on the site.

    Prices use '.' (Bs) or ',' ($) as thousands separators: '1.555.000',
    '149,800'. Areas use '.' as the decimal point: '203.37'.
    """
    if not text:
        return None
    match = NUMBER_RE.search(text)
    if not match:
        return None
    token = match.group(0)
    if "." in token and "," in token:
        # Both separators: the last one is the decimal point ('62,906.25', '1.234,50').
        decimal = "." if token.rfind(".") > token.rfind(",") else ","
        thousands = "," if decimal == "." else "."
        token = token.replace(thousands, "").replace(decimal, ".")
    elif THOUSANDS_RE.match(token):
        token = token.replace(".", "").replace(",", "")
    else:
        token = token.replace(",", ".")
        if token.count(".") > 1:
            return None
    try:
        return float(token)
    except ValueError:
        return None


def _parse_int(text: str | None) -> int | None:
    number = parse_number(text)
    return None if number is None else int(number)


def _card_texts(article_html: str) -> list[str]:
    text = TAG_RE.sub("\n", article_html)
    return [line for line in (_clean_text(part) for part in text.split("\n")) if line]


def _parse_features(text: str) -> tuple[int | None, int | None, float | None]:
    """'4 hab · 3 baños · 203.37 m²' -> (4, 3, 203.37). Missing parts are None."""
    bedrooms = bathrooms = area = None
    for part in (piece.strip() for piece in text.split("·")):
        lowered = part.lower()
        if "hab" in lowered:
            bedrooms = _parse_int(part)
        elif "baño" in lowered or "bano" in lowered:
            bathrooms = _parse_int(part)
        elif "m²" in lowered or "m2" in lowered:
            area = parse_number(part)
    return bedrooms, bathrooms, area


def city_from_location(location: str) -> str:
    """Department slug from 'Locality, Department' (e.g. 'La Guardia, Santa Cruz' -> 'santa-cruz')."""
    if not location:
        return "unknown"
    return slugify(location.rsplit(",", 1)[-1])


def parse_card(article_html: str, *, property_type: str, insert_datetime: str) -> Listing | None:
    """Turn one listing card into a Listing; None when the card has no listing link."""
    href = HREF_RE.search(article_html)
    if not href:
        return None
    slug = href.group(1)
    texts = _card_texts(article_html)

    # Card text order: operation badge, price block, title, location, features.
    # The badge is one operation ('Venta') or several ('Venta / Alquiler'); with
    # several, the price block repeats '<Operation>:', currency, amount.
    transaction_type = None
    index = 0
    if texts and all(part.strip() in TRANSACTION_TYPES for part in texts[0].split("/")):
        transaction_type = texts[0]
        index = 1

    prices: list[tuple[str | None, str, str]] = []  # (operation label, currency symbol, amount)
    label: str | None = None
    while index < len(texts):
        text = texts[index]
        if text.endswith(":") and text[:-1] in TRANSACTION_TYPES:
            label = text[:-1]
            index += 1
        elif text in CURRENCY_LABELS and index + 1 < len(texts):
            prices.append((label, text, texts[index + 1]))
            label = None
            index += 2
        else:
            break
    rest = texts[index:]
    title = rest[0] if rest else ""
    location = rest[1] if len(rest) > 1 else ""
    bedrooms, bathrooms, area = _parse_features(rest[2] if len(rest) > 2 else "")

    # price_amount/currency hold the first price shown (the sale price when a
    # listing is offered for sale and rent); price_text keeps every price.
    currency_symbol = prices[0][1] if prices else None
    price_amount = parse_number(prices[0][2]) if prices else None
    price_text = " | ".join(
        f"{op}: {symbol} {amount}" if op else f"{symbol} {amount}" for op, symbol, amount in prices
    )

    image = IMG_RE.search(article_html)
    thumbnail = unescape(image.group(1)) if image else None
    if thumbnail and thumbnail.startswith("/"):
        thumbnail = None  # site placeholder logo, not a listing image

    return Listing(
        insert_datetime=insert_datetime,
        city=city_from_location(location),
        property_id=slug,
        property_type=property_type,
        transaction_type=transaction_type,
        title=title,
        location=location,
        area_m2=area,
        bedrooms=bedrooms,
        bathrooms=bathrooms,
        price_text=price_text,
        price_amount=price_amount,
        currency=CURRENCY_LABELS.get(currency_symbol) if currency_symbol else None,
        url=f"{SEARCH_URL}/{slug}",
        thumbnail_url=thumbnail,
    )


def parse_results_page(html: str) -> tuple[list[str], int | None, int | None]:
    """Return (card HTML blocks, site total, last page number) for a results page."""
    total_match = TOTAL_RE.search(html)
    total = _parse_int(total_match.group(1)) if total_match else None

    start = html.find(GRID_START_MARKER)
    if start < 0:
        return [], total, None
    end = html.find(GRID_END_MARKER, start)
    grid = html[start : end if end > 0 else len(html)]
    pagination = html[end:] if end > 0 else ""
    # Only look at the pagination block so links elsewhere on the page don't count.
    footer = pagination.find("</nav>")
    page_numbers = [int(value) for value in PAGE_LINK_RE.findall(pagination[: footer if footer > 0 else 6000])]
    last_page = max(page_numbers) if page_numbers else 1
    return ARTICLE_RE.findall(grid), total, last_page


def build_search_url(type_id: int, page: int = 1) -> str:
    params = {"tipo_inmueble_id": type_id}
    if page > 1:
        params["page"] = page
    return f"{SEARCH_URL}?{urlencode(params)}"


def _random_delay() -> None:
    time.sleep(random.randint(DEFAULT_MIN_DELAY_MS, DEFAULT_MAX_DELAY_MS) / 1000)


def _request_html(url: str) -> str:
    headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "text/html", "Accept-Language": "es-BO,es;q=0.9"}
    last_error: Exception | None = None
    for attempt in range(1, DEFAULT_REQUEST_RETRIES + 1):
        try:
            with urlopen(Request(url, headers=headers), timeout=DEFAULT_REQUEST_TIMEOUT) as response:
                return response.read().decode("utf-8", errors="replace")
        except (HTTPError, URLError, TimeoutError) as error:
            last_error = error
            if attempt < DEFAULT_REQUEST_RETRIES:
                time.sleep(2 * attempt)
    raise RuntimeError(f"Failed to fetch {url}: {last_error}")


def assert_allowed_by_robots(urls: list[str]) -> None:
    """Stop if robots.txt disallows the listing pages for general crawlers."""
    parser = RobotFileParser()
    parser.parse(_request_html(ROBOTS_URL).splitlines())
    blocked = [url for url in urls if not parser.can_fetch("*", url)]
    if blocked:
        raise RuntimeError(f"robots.txt disallows: {', '.join(blocked)}")


def scrape_listings(
    *,
    type_ids: tuple[int, ...] | list[int] = DEFAULT_TYPE_IDS,
    limit: int | None = None,
    max_pages: int = DEFAULT_MAX_PAGES,
    completeness: list[dict] | None = None,
    completeness_tolerance: float = DEFAULT_COMPLETENESS_TOLERANCE,
) -> list[Listing]:
    """Scrape every page of each property-type search.

    One record per search is appended to ``completeness`` (rows read vs. the
    site total, before de-duplication).
    """
    insert_datetime = datetime.now(timezone.utc).isoformat()
    assert_allowed_by_robots([build_search_url(type_id) for type_id in type_ids])

    listings: list[Listing] = []
    seen: set[str] = set()

    for type_id in type_ids:
        property_type = PROPERTY_TYPES[type_id]
        search_url = build_search_url(type_id)
        expected: int | None = None
        last_page: int | None = None
        rows_read = 0
        unique_in_search = 0
        pages = 0
        limited = False

        page = 1
        while page <= max_pages:
            if pages:
                _random_delay()
            cards, total, page_last = parse_results_page(_request_html(build_search_url(type_id, page)))
            pages += 1
            if page == 1:
                expected, last_page = total, page_last
                print(f"Search '{property_type}': {expected} listings reported, {last_page} page(s)")
            if not cards:
                break

            rows_read += len(cards)
            for card in cards:
                listing = parse_card(card, property_type=property_type, insert_datetime=insert_datetime)
                if listing is None or listing.property_id in seen:
                    continue
                seen.add(listing.property_id)
                listings.append(listing)
                unique_in_search += 1
                if limit is not None and len(listings) >= limit:
                    limited = True
                    break
            if limited or (last_page is not None and page >= last_page):
                break
            page += 1

        if completeness is not None:
            completeness.append(
                build_record(
                    url=search_url,
                    city=property_type,
                    heading=f"{expected} propiedades encontradas ({property_type})",
                    expected=expected,
                    scraped=unique_in_search,
                    rows_read=rows_read,
                    pages=pages,
                    tolerance=completeness_tolerance,
                    limited=limited,
                )
            )
        if limited:
            break
        _random_delay()

    return listings


def listings_to_dataframe(listings: list[Listing]) -> pd.DataFrame:
    return pd.DataFrame(asdict(listing) for listing in listings)


def export_json(listings: list[Listing], output_path: str | Path) -> None:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump([asdict(listing) for listing in listings], handle, ensure_ascii=False, indent=2)
