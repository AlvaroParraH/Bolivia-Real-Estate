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


if __name__ == "__main__":
    unittest.main()
