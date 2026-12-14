"""The +/-5% completeness check applies to every scraper (no network).

Pins the shared tolerance and its boundaries, checks that each runner
defaults to it, and covers the ALFA scrape loop's completeness record
(C21, RE/MAX and Firmacasas have their own tests).
"""

from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import alfa_scraper  # noqa: E402
from completeness import DEFAULT_COMPLETENESS_TOLERANCE, validate_completeness  # noqa: E402

RUNNERS = ("run_c21", "run_remax", "run_firmacasas", "run_alfa")
SCRAPERS = ("c21_scraper", "remax_scraper", "firmacasas_scraper", "alfa_scraper")


class ToleranceTests(unittest.TestCase):
    def test_shared_tolerance_is_five_percent(self):
        self.assertEqual(DEFAULT_COMPLETENESS_TOLERANCE, 0.05)

    def test_boundaries_are_inclusive_on_both_sides(self):
        cases = {95: "ok", 100: "ok", 105: "ok", 94: "below_range", 106: "above_range"}
        for scraped, status in cases.items():
            with self.subTest(scraped=scraped):
                self.assertEqual(validate_completeness(100, scraped)["status"], status)

    def test_every_runner_defaults_to_five_percent(self):
        for name in RUNNERS:
            with self.subTest(runner=name):
                args = importlib.import_module(name).build_parser().parse_args([])
                self.assertEqual(args.completeness_tolerance, 0.05)
                self.assertFalse(args.allow_incomplete)

    def test_every_scraper_defaults_to_five_percent(self):
        for name in SCRAPERS:
            with self.subTest(scraper=name):
                module = importlib.import_module(name)
                self.assertEqual(module.DEFAULT_COMPLETENESS_TOLERANCE, 0.05)


class AlfaCompletenessTests(unittest.TestCase):
    """ALFA: rows read across all pages of a search are checked against the site total."""

    def _scrape(self, pages: dict[int, list[str]], total: int, **kwargs) -> list[dict]:
        last_page = max(pages)

        def fake_parse_results_page(url: str):
            page = int(url.rsplit("page=", 1)[1]) if "page=" in url else 1
            return pages.get(page, []), total, last_page

        completeness: list[dict] = []
        with (
            mock.patch.object(alfa_scraper, "assert_allowed_by_robots"),
            mock.patch.object(alfa_scraper, "_random_delay"),
            mock.patch.object(alfa_scraper, "_request_html", side_effect=lambda url: url),
            mock.patch.object(alfa_scraper, "parse_results_page", side_effect=fake_parse_results_page),
            mock.patch.object(
                alfa_scraper,
                "parse_card",
                side_effect=lambda card, **_: SimpleNamespace(property_id=card),
            ),
        ):
            alfa_scraper.scrape_listings(type_ids=(6,), completeness=completeness, **kwargs)
        return completeness

    def test_complete_search_is_ok(self):
        pages = {1: [f"a{i}" for i in range(12)], 2: [f"b{i}" for i in range(12)], 3: [f"c{i}" for i in range(6)]}
        (record,) = self._scrape(pages, total=30)
        self.assertEqual(record["status"], "ok")
        self.assertEqual(record["expected"], 30)

    def test_missing_page_is_below_range(self):
        pages = {1: [f"a{i}" for i in range(12)], 2: [], 3: [f"c{i}" for i in range(6)]}
        (record,) = self._scrape(pages, total=30)
        self.assertEqual(record["status"], "below_range")

    def test_limit_is_reported_as_limited_not_failed(self):
        pages = {1: [f"a{i}" for i in range(12)], 2: [f"b{i}" for i in range(12)]}
        (record,) = self._scrape(pages, total=24, limit=5)
        self.assertEqual(record["status"], "limited")


if __name__ == "__main__":
    unittest.main()
