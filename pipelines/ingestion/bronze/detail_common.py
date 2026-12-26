"""Helpers shared by the listing-detail scrapers (C21, RE/MAX, Firmacasas).

Each detail scraper keeps an allow-list of fields: a record is built only from
the fields it names, so agent, owner and office data never reach a file.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/149.0.0.0 Safari/537.36"
)
DEFAULT_REQUEST_TIMEOUT = 60
DEFAULT_REQUEST_RETRIES = 3
DEFAULT_RETRY_WAIT_S = 2.0

FETCH_OK = "ok"
FETCH_NOT_FOUND = "not_found"


class NotFound(Exception):
    """The site answered 404 for a listing."""


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_text(value: Any) -> str | None:
    """Single-spaced text; None for empty values, dicts and lists."""
    if value is None or isinstance(value, (dict, list)):
        return None
    text = " ".join(str(value).split())
    return text or None


def to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip().replace(",", ""))
    except ValueError:
        return None
    return number if number == number else None  # drop NaN


def to_int(value: Any) -> int | None:
    number = to_float(value)
    return None if number is None else int(round(number))


def to_flag(value: Any) -> int | None:
    """1/0 for a yes/no value (bool, 0/1, '0'/'1', 'true'); None when missing."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        return int(value.strip().lower() in ("1", "true", "si", "sí"))
    return int(bool(value))


def coordinate(value: Any, limit: float) -> float | None:
    """A latitude (limit 90) or longitude (limit 180); 0 and out-of-range values are dropped."""
    number = to_float(value)
    if number is None or number == 0 or abs(number) > limit:
        return None
    return number


def nested(record: Any, *keys: str) -> Any:
    """``record[k1][k2]...``, or None as soon as a level is missing or not a dict."""
    for key in keys:
        if not isinstance(record, dict):
            return None
        record = record.get(key)
    return record
