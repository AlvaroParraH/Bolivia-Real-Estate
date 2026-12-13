"""Unit tests for the RE/MAX search configuration (no network access)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import completeness  # noqa: E402
import remax_scraper  # noqa: E402


class RemaxSearchesTest(unittest.TestCase):
    def test_default_is_whole_site(self) -> None:
        self.assertEqual(remax_scraper.DEFAULT_URLS, ("https://remax.bo/search/",))

    def test_categories_cover_sale_rent_and_anticretico(self) -> None:
        paths = {url.removeprefix("https://remax.bo/search/").strip("/") for url in remax_scraper.CATEGORY_URLS}
        self.assertEqual(len(paths), 8)
        for path in ("venta/casa", "venta/departamento", "venta/terreno", "alquiler/departamento", "anticretico/casa"):
            self.assertIn(path, paths)

    def test_uses_shared_tolerance(self) -> None:
        # 5,756 reported -> 5,468.2..6,043.8 accepted.
        result = completeness.validate_completeness(5756, 5700)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(completeness.validate_completeness(5756, 1029)["status"], "below_range")


class RowsReadValidationTest(unittest.TestCase):
    """RE/MAX's total counts one row per presenting agent; validate rows, report duplicates."""

    def _record(self, **kwargs):
        base = dict(url="u", city="all", heading="h", expected=5762, scraped=5642, pages=289,
                    tolerance=0.05, limited=False)
        base.update(kwargs)
        return completeness.build_record(**base)

    def test_rows_read_is_validated_not_unique_listings(self) -> None:
        record = self._record(rows_read=5762)
        self.assertEqual(record["status"], "ok")
        self.assertEqual(record["validated"], 5762)
        self.assertEqual(record["duplicates"], 120)
        self.assertEqual(record["gap"], 0)

    def test_many_duplicates_do_not_fail_complete_data(self) -> None:
        # 20% shared listings: unique count alone would be below range.
        self.assertEqual(self._record(scraped=4600, rows_read=5762)["status"], "ok")

    def test_missing_rows_still_fail(self) -> None:
        self.assertEqual(self._record(scraped=4000, rows_read=4100)["status"], "below_range")

    def test_without_rows_read_falls_back_to_unique(self) -> None:
        record = self._record()
        self.assertIsNone(record["duplicates"])
        self.assertEqual(record["validated"], 5642)


if __name__ == "__main__":
    unittest.main()
