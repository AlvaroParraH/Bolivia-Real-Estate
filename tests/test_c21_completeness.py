"""Unit tests for the C21 completeness validator (no network access).

Run from the project root:
    uv run python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

from c21_scraper import RESULT_COUNT_RE, validate_completeness  # noqa: E402  (re-exported from completeness.py)


class ValidateCompletenessTest(unittest.TestCase):
    def test_interval_for_100_is_95_to_105(self) -> None:
        for scraped in (95, 100, 105):
            self.assertEqual(validate_completeness(100, scraped, tolerance=0.05)["status"], "ok", scraped)

    def test_below_interval(self) -> None:
        result = validate_completeness(100, 94, tolerance=0.05)
        self.assertEqual(result["status"], "below_range")
        self.assertEqual(result["gap"], 6)

    def test_above_interval(self) -> None:
        self.assertEqual(validate_completeness(100, 106, tolerance=0.05)["status"], "above_range")

    def test_previous_page_cap_is_detected(self) -> None:
        # 2026-12-12: Santa Cruz land for sale reported 1,442 but only 1,000 were scraped.
        self.assertEqual(validate_completeness(1442, 1000)["status"], "below_range")

    def test_small_totals_require_exact_match(self) -> None:
        self.assertEqual(validate_completeness(1, 1)["status"], "ok")
        self.assertEqual(validate_completeness(1, 0)["status"], "below_range")
        self.assertEqual(validate_completeness(0, 0)["status"], "ok")

    def test_limit_marks_shortfall_as_limited(self) -> None:
        self.assertEqual(validate_completeness(1000, 10, limited=True)["status"], "limited")

    def test_unknown_when_total_missing(self) -> None:
        self.assertEqual(validate_completeness(None, 50)["status"], "unknown")

    def test_custom_tolerance(self) -> None:
        self.assertEqual(validate_completeness(100, 90, tolerance=0.10)["status"], "ok")
        with self.assertRaises(ValueError):
            validate_completeness(100, 100, tolerance=-0.1)


class ResultHeadingTest(unittest.TestCase):
    def test_parses_thousands_separator(self) -> None:
        match = RESULT_COUNT_RE.match("1.137 Departamentos y Penthouses en Venta Santa Cruz")
        self.assertIsNotNone(match)
        self.assertEqual(int(match.group(1).replace(".", "")), 1137)


if __name__ == "__main__":
    unittest.main()
