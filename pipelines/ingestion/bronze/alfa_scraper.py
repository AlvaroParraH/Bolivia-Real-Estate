"""Scraper for ALFA Inmobiliaria (https://alfa.bo) listings.

The site is server-rendered (Astro). With a filter active, /propiedades shows a
paginated grid of 12 listing cards per page and a results indicator such as
"5105 propiedades encontradas". The scraper runs one search per property type
(tipo_inmueble_id), which labels every listing with a reliable type and gives a
site-reported total per search for the completeness check.

The site serves at most 50 pages (600 listings) per search: since December
2026 every page number past 50 returns page 50 again. A search reporting more
than that is split by department (departamento_id) and then by halving the
price range (precio_min/precio_max) until every piece fits under the cap.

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
# alfa.bo serves pages 1-50 only; any later page number returns page 50 again.
SITE_MAX_PAGES = 50
MAX_RESULTS_PER_SEARCH = SITE_MAX_PAGES * RESULTS_PER_PAGE
# First price cut when a department is still above the cap. Prices are raw
# numbers in each listing's currency (Bs or USD); the filter compares them as is.
INITIAL_PRICE_SPLIT = 100_000

# Values of the site's "Ciudad / Departamento" filter (departamento_id).
DEPARTMENTS = {
    1: "Chuquisaca",
    2: "La Paz",
    3: "Cochabamba",
    4: "Oruro",
    5: "Potosí",
    6: "Tarija",
    7: "Santa Cruz",
    8: "Beni",
    9: "Pando",
}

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


def build_search_url(type_id: int, page: int = 1, filters: dict[str, int] | None = None) -> str:
    params: dict[str, int] = {"tipo_inmueble_id": type_id, **(filters or {})}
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


def split_filters(filters: dict[str, int]) -> list[dict[str, int]]:
    """Narrower searches that together cover ``filters``; empty when it cannot be split.

    First by department, then by halving the price range. Price bounds are
    inclusive on both sides, so a listing priced exactly at a cut appears in
    both halves; it is kept once (by id).
    """
    if "departamento_id" not in filters:
        return [{**filters, "departamento_id": dep_id} for dep_id in DEPARTMENTS]
    low = filters.get("precio_min", 0)
    high = filters.get("precio_max")
    if high is None:
        middle = max(low * 2, low + INITIAL_PRICE_SPLIT)
        return [{**filters, "precio_min": low, "precio_max": middle}, {**filters, "precio_min": middle}]
    if high - low < 2:
        return []
    middle = (low + high) // 2
    return [{**filters, "precio_min": low, "precio_max": middle}, {**filters, "precio_min": middle, "precio_max": high}]


def _collect_search(
    type_id: int,
    filters: dict[str, int],
    stats: dict[str, int],
    *,
    first_page: tuple[list[str], int | None, int | None] | None = None,
    max_pages: int,
) -> list[str]:
    """Card HTML for every listing of one search, splitting it while it is above the site cap."""
    if first_page is None:
        _random_delay()
        first_page = parse_results_page(_request_html(build_search_url(type_id, 1, filters)))
        stats["pages"] += 1
    cards, total, last_page = first_page

    if total is not None and total > MAX_RESULTS_PER_SEARCH:
        narrower = split_filters(filters)
        if narrower:
            stats["splits"] += 1
            collected: list[str] = []
            for child in narrower:
                collected.extend(_collect_search(type_id, child, stats, max_pages=max_pages))
            return collected
        print(f"WARNING: cannot split {build_search_url(type_id, 1, filters)} below {MAX_RESULTS_PER_SEARCH} results")

    collected = list(cards)
    previous = cards
    page = 2
    while cards and last_page is not None and page <= min(last_page, max_pages):
        _random_delay()
        cards, _, _ = parse_results_page(_request_html(build_search_url(type_id, page, filters)))
        stats["pages"] += 1
        if not cards or cards == previous:
            # Past the site cap the same page comes back; stop instead of re-reading it.
            break
        collected.extend(cards)
        previous = cards
        page += 1
    stats["leaf_searches"] += 1
    return collected


def scrape_listings(
    *,
    type_ids: tuple[int, ...] | list[int] = DEFAULT_TYPE_IDS,
    limit: int | None = None,
    max_pages: int = DEFAULT_MAX_PAGES,
    completeness: list[dict] | None = None,
    completeness_tolerance: float = DEFAULT_COMPLETENESS_TOLERANCE,
) -> list[Listing]:
    """Scrape every listing of each property-type search.

    A search above the site's 600-result cap is split into narrower searches
    (see ``split_filters``). One completeness record per property type is
    appended to ``completeness``: the unique listings found for that type are
    checked against the total the site reports for the unfiltered type search.
    """
    insert_datetime = datetime.now(timezone.utc).isoformat()
    assert_allowed_by_robots([build_search_url(type_id) for type_id in type_ids])

    listings: list[Listing] = []
    seen: set[str] = set()

    for index, type_id in enumerate(type_ids):
        if index:
            _random_delay()
        property_type = PROPERTY_TYPES[type_id]
        search_url = build_search_url(type_id)
        first_page = parse_results_page(_request_html(search_url))
        expected, last_page = first_page[1], first_page[2]
        print(f"Search '{property_type}': {expected} listings reported, {last_page} page(s)")

        stats = {"pages": 1, "splits": 0, "leaf_searches": 0}
        cards = _collect_search(type_id, {}, stats, first_page=first_page, max_pages=max_pages)
        if stats["splits"]:
            print(
                f"Search '{property_type}': above the {MAX_RESULTS_PER_SEARCH}-result site cap, "
                f"split into {stats['leaf_searches']} narrower searches"
            )

        in_type: set[str] = set()
        limited = False
        for card in cards:
            listing = parse_card(card, property_type=property_type, insert_datetime=insert_datetime)
            if listing is None or listing.property_id in in_type:
                continue
            in_type.add(listing.property_id)
            if listing.property_id not in seen:
                seen.add(listing.property_id)
                listings.append(listing)
            if limit is not None and len(listings) >= limit:
                limited = True
                break

        if completeness is not None:
            completeness.append(
                build_record(
                    url=search_url,
                    city=property_type,
                    heading=f"{expected} propiedades encontradas ({property_type})",
                    expected=expected,
                    scraped=len(in_type),
                    rows_read=len(cards),
                    pages=stats["pages"],
                    tolerance=completeness_tolerance,
                    limited=limited,
                    validate_unique=True,
                )
            )
        if limited:
            break

    return listings


def export_json(listings: list[Listing], output_path: str | Path) -> None:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump([asdict(listing) for listing in listings], handle, ensure_ascii=False, indent=2)
