"""Completeness validation shared by the scrapers.

Each search page on the source sites reports how many listings match the
search. A scraper records that total (``expected``) and the rows it actually
collected (``scraped``); ``validate_completeness`` accepts the result when the
scraped count is within +/- ``tolerance`` of the reported total.
"""

from __future__ import annotations

from pathlib import Path

# 0.05 means a reported total of 100 accepts 95..105 scraped listings.
DEFAULT_COMPLETENESS_TOLERANCE = 0.05

# Statuses that fail a run (``limited`` and ``ok`` do not).
OUT_OF_RANGE_STATUSES = ("below_range", "above_range", "unknown")


def validate_completeness(
    expected: int | None,
    scraped: int,
    *,
    tolerance: float = DEFAULT_COMPLETENESS_TOLERANCE,
    limited: bool = False,
) -> dict[str, object]:
    """Check scraped rows against the site-reported total within +/- tolerance.

    Returns a dict with ``status``, ``gap`` and the acceptance interval:
      ok             - scraped within [expected * (1 - tol), expected * (1 + tol)]
      below_range    - fewer rows than the interval allows (data missing)
      above_range    - more rows than the interval allows (duplicates/wrong search)
      limited        - below range, but --limit stopped the scrape on purpose
      unknown        - the site total could not be read
    """
    if tolerance < 0:
        raise ValueError("tolerance must be >= 0")
    if expected is None:
        return {"status": "unknown", "min_accepted": None, "max_accepted": None, "gap": None}

    min_accepted = expected * (1 - tolerance)
    max_accepted = expected * (1 + tolerance)
    if scraped < min_accepted:
        status = "limited" if limited else "below_range"
    elif scraped > max_accepted:
        status = "above_range"
    else:
        status = "ok"
    return {
        "status": status,
        "min_accepted": round(min_accepted, 2),
        "max_accepted": round(max_accepted, 2),
        "gap": expected - scraped,
    }


def build_record(
    *,
    url: str,
    city: str,
    heading: str,
    expected: int | None,
    scraped: int,
    pages: int,
    tolerance: float,
    limited: bool,
    rows_read: int | None = None,
    validate_unique: bool = False,
) -> dict[str, object]:
    """Validate one search and return the record stored in the completeness list.

    ``rows_read`` is the number of result rows the site returned before
    de-duplication. When given, it is what gets validated against ``expected``,
    because the site's total counts rows (RE/MAX lists a property once per
    presenting agent), while ``scraped`` counts unique listings kept.

    ``validate_unique`` validates ``scraped`` instead, for sites whose total
    counts unique listings (ALFA): there, repeated rows mean pages were served
    twice, not that a listing has several agents.
    """
    validated = scraped if rows_read is None or validate_unique else rows_read
    duplicates = None if rows_read is None else rows_read - scraped
    check = validate_completeness(expected, validated, tolerance=tolerance, limited=limited)
    accepted = (
        "" if check["min_accepted"] is None else f", accepted {check['min_accepted']:g}-{check['max_accepted']:g}"
    )
    if rows_read is None:
        counts = f"scraped {scraped} of {expected} reported by site{accepted}"
    else:
        counts = (
            f"read {rows_read} rows of {expected} reported by site{accepted}; "
            f"{duplicates} duplicate row(s) removed -> {scraped} unique listings"
        )
    print(f"Processed '{city}': {counts} ({pages} page(s)) [{check['status']}] - {heading}")
    if check["status"] in OUT_OF_RANGE_STATUSES:
        print(f"WARNING: completeness {check['status']} for {url}")
    return {
        "url": url,
        "city": city,
        "heading": heading,
        "expected": expected,
        "scraped": scraped,
        "rows_read": rows_read,
        "duplicates": duplicates,
        "validated": validated,
        "pages": pages,
        "tolerance": tolerance,
        **check,
    }


def report_completeness(
    log_file: Path,
    *,
    source: str,
    run_timestamp: str,
    completeness: list[dict],
) -> list[dict]:
    """Print a run summary, append one log line per search, return the failed searches."""
    if not completeness:
        return []
    expected = sum(item["expected"] or 0 for item in completeness)
    validated = sum(item["validated"] for item in completeness)
    scraped = sum(item["scraped"] for item in completeness)
    duplicates = sum(item["duplicates"] or 0 for item in completeness)
    failed = [item for item in completeness if item["status"] in OUT_OF_RANGE_STATUSES]
    tolerance = completeness[0]["tolerance"]

    print(
        f"Completeness ({source}): {validated} of {expected} rows reported by the site "
        f"(tolerance +/-{tolerance:.0%}); {len(completeness) - len(failed)}/{len(completeness)} searches accepted; "
        f"{duplicates} duplicate row(s) removed -> {scraped} unique listings"
    )
    for item in failed:
        if item["status"] == "unknown":
            print(f"  UNKNOWN total (not found on page): {item['url']}")
        else:
            print(
                f"  {str(item['status']).upper()} {item['heading'] or item['url']}: counted {item['validated']}, "
                f"accepted {item['min_accepted']:g}-{item['max_accepted']:g}"
            )

    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        for item in completeness:
            handle.write(
                f"{run_timestamp}\tevent={source}_completeness\tstatus={item['status']}"
                f"\tcity={item['city']}\texpected={item['expected']}\trows_read={item['rows_read']}"
                f"\tduplicates={item['duplicates']}\tscraped={item['scraped']}"
                f"\tmin_accepted={item['min_accepted']}\tmax_accepted={item['max_accepted']}"
                f"\tpages={item['pages']}\turl={item['url']}\n"
            )
    return failed
