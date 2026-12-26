"""ALFA's visible-browser, manually transcribed listing details."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import alfa_detail_scraper as details  # noqa: E402
import detail_runner  # noqa: E402
import run_alfa_details as runner  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

URL = "https://alfa.bo/propiedades/casa-ejemplo"


class CaptureTests(unittest.TestCase):
    def test_transcribes_fields_after_opening_visible_listing(self):
        prompt = mock.Mock(
            side_effect=["y", "Av. Ejemplo 123", "-17.78", "-63.18", "2026-12-20"]
        )
        open_page = mock.Mock(return_value=True)

        record = details.capture_detail("casa-ejemplo", URL, prompt=prompt, open_page=open_page)

        open_page.assert_called_once_with(URL, new=0, autoraise=True)
        self.assertEqual(record.fetch_status, "ok")
        self.assertEqual(record.address, "Av. Ejemplo 123")
        self.assertEqual((record.latitude, record.longitude), (-17.78, -63.18))
        self.assertEqual(record.listed_on, "2026-12-20")

    def test_hidden_fields_can_be_left_blank(self):
        record = details.capture_detail(
            "casa-ejemplo",
            URL,
            prompt=mock.Mock(side_effect=["y", "", "", "", ""]),
            open_page=mock.Mock(return_value=True),
        )
        self.assertIsNone(record.address)
        self.assertIsNone(record.latitude)
        self.assertIsNone(record.longitude)
        self.assertIsNone(record.listed_on)

    def test_invalid_coordinates_and_dates_are_reprompted(self):
        prompt = mock.Mock(
            side_effect=["y", "", "91", "-17.78", "0", "-63.18", "2026-02-30", "2026-02-28"]
        )
        record = details.capture_detail("casa-ejemplo", URL, prompt=prompt, open_page=mock.Mock(return_value=True))
        self.assertEqual((record.latitude, record.longitude), (-17.78, -63.18))
        self.assertEqual(record.listed_on, "2026-02-28")

    def test_user_confirmed_removed_listing_is_recorded(self):
        record = details.capture_detail(
            "casa-ejemplo",
            URL,
            prompt=mock.Mock(return_value="n"),
            open_page=mock.Mock(return_value=True),
        )
        self.assertEqual(record.fetch_status, "not_found")
        self.assertIsNone(record.address)

    def test_skipping_a_blocked_or_unclear_page_leaves_it_retryable(self):
        with self.assertRaisesRegex(RuntimeError, "will be retried"):
            details.capture_detail(
                "casa-ejemplo",
                URL,
                prompt=mock.Mock(return_value="s"),
                open_page=mock.Mock(return_value=True),
            )

    def test_browser_failure_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "Could not open"):
            details.capture_detail(
                "casa-ejemplo",
                URL,
                prompt=mock.Mock(),
                open_page=mock.Mock(return_value=False),
            )

    def test_parquet_schema(self):
        record = details.capture_detail(
            "casa-ejemplo",
            URL,
            prompt=mock.Mock(side_effect=["y", "", "-17.78", "-63.18", ""]),
            open_page=mock.Mock(return_value=True),
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "details.parquet"
            detail_runner.write_parquet([record], path)
            schema = {field.name: str(field.type) for field in pq.read_table(path).schema}
        self.assertEqual(schema["insert_datetime"], "timestamp[us, tz=UTC]")
        self.assertEqual(schema["latitude"], "double")
        self.assertEqual(schema["listed_on"], "string")


class RunnerTests(unittest.TestCase):
    def test_property_id_validation(self):
        self.assertEqual(details.property_id_from_url(URL), "casa-ejemplo")
        for invalid in (
            "https://alfa.bo/propiedades",
            "https://alfa.bo.evil.example/propiedades/casa-ejemplo",
            "https://user@alfa.bo/propiedades/casa-ejemplo",
            "https://alfa.bo:8443/propiedades/casa-ejemplo",
            "https://alfa.bo/propiedades/casa/ejemplo",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                details.property_id_from_url(invalid)

    def test_explicit_urls_are_deduplicated(self):
        todo = detail_runner.todo_from_urls(runner.SOURCE, [URL, URL, "https://www.alfa.bo/propiedades/otra"])
        self.assertEqual(todo, [("casa-ejemplo", URL), ("otra", "https://www.alfa.bo/propiedades/otra")])

    def test_todo_query_and_copy_target_alfa_details(self):
        todo_sql = " ".join(runner.SOURCE.todo_sql().split()).lower()
        self.assertIn("raw_alfa_listings as listings", todo_sql)
        self.assertIn("raw_alfa_listing_details", todo_sql)
        copy_sql = runner.SOURCE.copy_sql()
        self.assertTrue(copy_sql.startswith("COPY INTO BOLIVIA_REAL_ESTATE.BRONZE.RAW_ALFA_LISTING_DETAILS ("))
        self.assertIn("/alfa_details/", copy_sql)


if __name__ == "__main__":
    unittest.main()
