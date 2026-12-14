"""Unit tests for Firmacasas category coverage and completeness (API mocked, no network)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import firmacasas_scraper  # noqa: E402


def _record(listing_id: int, category: int = 1) -> dict:
    return {
        "id": listing_id,
        "code": f"FA{listing_id}",
        "property_category": category,
        "property_type": 2,
        "currency_type": 0,
        "price": "100000.00",
        "property_title": "Casa",
        "zone": {"name": "Sopocachi", "city": {"name": "La Paz"}},
        "created_by": {},
    }


def _fake_api(pages: list[list[dict]], count: int):
    """Return a _request_json replacement serving ``pages`` and recording payloads."""
    payloads: list[dict] = []

    def fake(url: str, *, payload: dict | None = None) -> dict:
        payloads.append(payload or {})
        page = int(url.rsplit("page=", 1)[-1])
        has_next = page < len(pages)
        return {"count": count, "next": f"x?page={page + 1}" if has_next else None, "results": pages[page - 1]}

    return fake, payloads


class FirmacasasCoverageTest(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.object(firmacasas_scraper, "_random_delay", lambda: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _scrape(self, pages: list[list[dict]], count: int, **kwargs):
        fake, payloads = _fake_api(pages, count)
        completeness: list[dict] = []
        with mock.patch.object(firmacasas_scraper, "_request_json", fake), mock.patch("builtins.print"):
            listings = firmacasas_scraper.scrape_listings(completeness=completeness, **kwargs)
        return listings, completeness, payloads

    def test_default_sends_no_category_or_type_filter(self) -> None:
        _, _, payloads = self._scrape([[_record(1)]], 1)
        self.assertIsNone(payloads[0]["property_category"])
        self.assertIsNone(payloads[0]["property_type"])

    def test_deposito_and_unknown_categories_are_labelled(self) -> None:
        listings, _, _ = self._scrape([[_record(1, category=11), _record(2, category=99)]], 2)
        self.assertEqual([listing.property_category for listing in listings], ["Depósito", "Unknown (99)"])

    def test_complete_scrape_is_ok(self) -> None:
        pages = [[_record(1), _record(2)], [_record(3)]]
        listings, completeness, _ = self._scrape(pages, 3)
        self.assertEqual(len(listings), 3)
        self.assertEqual(completeness[0]["status"], "ok")
        self.assertEqual((completeness[0]["expected"], completeness[0]["rows_read"], completeness[0]["pages"]), (3, 3, 2))

    def test_missing_rows_are_below_range(self) -> None:
        _, completeness, _ = self._scrape([[_record(1)] * 1], 723)
        self.assertEqual(completeness[0]["status"], "below_range")

    def test_duplicate_rows_are_removed_but_counted_as_read(self) -> None:
        listings, completeness, _ = self._scrape([[_record(1), _record(2)], [_record(2)]], 3)
        self.assertEqual(len(listings), 2)
        self.assertEqual((completeness[0]["rows_read"], completeness[0]["duplicates"]), (3, 1))
        self.assertEqual(completeness[0]["status"], "ok")

    def test_limit_marks_the_check_as_limited(self) -> None:
        listings, completeness, _ = self._scrape([[_record(1), _record(2)], [_record(3)]], 3, limit=1)
        self.assertEqual(len(listings), 1)
        self.assertEqual(completeness[0]["status"], "limited")


if __name__ == "__main__":
    unittest.main()
