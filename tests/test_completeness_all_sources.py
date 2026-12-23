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


    def test_repeated_pages_fail_the_check(self):
        # The site cap: past the last real page the same page is served again.
        # Rows read still match the total, but unique listings do not.
        repeated = [f"z{i}" for i in range(12)]
        pages = {1: [f"a{i}" for i in range(12)], 2: repeated, 3: repeated, 4: repeated}
        (record,) = self._scrape(pages, total=48)
        self.assertEqual(record["scraped"], 24)
        self.assertEqual(record["status"], "below_range")


class AlfaSiteCapTests(unittest.TestCase):
    """ALFA: searches above the 600-result cap are split until each piece fits."""

    def test_split_order_department_then_price(self):
        by_department = alfa_scraper.split_filters({})
        self.assertEqual([f["departamento_id"] for f in by_department], list(alfa_scraper.DEPARTMENTS))
        self.assertEqual(
            alfa_scraper.split_filters({"departamento_id": 3}),
            [
                {"departamento_id": 3, "precio_min": 0, "precio_max": 100_000},
                {"departamento_id": 3, "precio_min": 100_000},
            ],
        )
        self.assertEqual(
            alfa_scraper.split_filters({"departamento_id": 3, "precio_min": 100_000}),
            [
                {"departamento_id": 3, "precio_min": 100_000, "precio_max": 200_000},
                {"departamento_id": 3, "precio_min": 200_000},
            ],
        )
        self.assertEqual(
            alfa_scraper.split_filters({"departamento_id": 3, "precio_min": 0, "precio_max": 100_000}),
            [
                {"departamento_id": 3, "precio_min": 0, "precio_max": 50_000},
                {"departamento_id": 3, "precio_min": 50_000, "precio_max": 100_000},
            ],
        )
        self.assertEqual(alfa_scraper.split_filters({"departamento_id": 3, "precio_min": 5, "precio_max": 6}), [])

    def test_large_search_is_split_and_complete(self):
        # 700 listings for the type: 650 in Cochabamba (still above the cap, so
        # split by price) and 50 in Santa Cruz; one listing sits on the price cut.
        cochabamba_low = [f"cbb{i}" for i in range(325)]
        cochabamba_high = ["cbb324"] + [f"cbb{i}" for i in range(325, 650)]
        santa_cruz = [f"scz{i}" for i in range(50)]
        searches = {
            (): 700,
            (("departamento_id", "3"),): cochabamba_low + cochabamba_high[1:],
            (("departamento_id", "3"), ("precio_max", "100000"), ("precio_min", "0")): cochabamba_low,
            (("departamento_id", "3"), ("precio_min", "100000")): cochabamba_high,
            (("departamento_id", "7"),): santa_cruz,
        }

        def fake_parse_results_page(url: str):
            from urllib.parse import parse_qsl, urlsplit

            params = dict(parse_qsl(urlsplit(url).query))
            params.pop("tipo_inmueble_id")
            page = int(params.pop("page", 1))
            listing_ids = searches.get(tuple(sorted(params.items())), [])
            if isinstance(listing_ids, int):  # unfiltered search: only its total matters
                return [f"top{i}" for i in range(12)], listing_ids, 59
            total = len(listing_ids)
            last_page = max(1, -(-total // 12))
            capped = min(page, alfa_scraper.SITE_MAX_PAGES)
            return listing_ids[(capped - 1) * 12 : capped * 12], total, last_page

        completeness: list[dict] = []
        with (
            mock.patch.object(alfa_scraper, "assert_allowed_by_robots"),
            mock.patch.object(alfa_scraper, "_random_delay"),
            mock.patch.object(alfa_scraper, "_request_html", side_effect=lambda url: url),
            mock.patch.object(alfa_scraper, "parse_results_page", side_effect=fake_parse_results_page),
            mock.patch.object(alfa_scraper, "parse_card", side_effect=lambda card, **_: SimpleNamespace(property_id=card)),
        ):
            listings = alfa_scraper.scrape_listings(type_ids=(1,), completeness=completeness)

        ids = {listing.property_id for listing in listings}
        self.assertEqual(len(ids), 700)
        self.assertFalse(any(listing_id.startswith("top") for listing_id in ids))
        (record,) = completeness
        self.assertEqual(record["status"], "ok")
        self.assertEqual(record["scraped"], 700)
        self.assertEqual(record["duplicates"], 1)  # the listing on the price cut


if __name__ == "__main__":
    unittest.main()
