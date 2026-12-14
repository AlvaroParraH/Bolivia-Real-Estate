"""Unit tests for the typed Parquet writer shared by all scrapers (no network)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

import alfa_scraper  # noqa: E402
import c21_scraper  # noqa: E402
import firmacasas_scraper  # noqa: E402
import remax_scraper  # noqa: E402
from parquet_export import schema_for, write_parquet  # noqa: E402


@dataclass
class _Row:
    insert_datetime: str
    city: str
    listing_id: int
    bedrooms: int | None
    price_amount: float | None
    thumbnail_url: str | None


class SchemaTests(unittest.TestCase):
    def test_types_follow_dataclass_hints(self):
        schema = schema_for(_Row)
        self.assertEqual(schema.names, ["insert_datetime", "city", "listing_id", "bedrooms", "price_amount", "thumbnail_url"])
        self.assertEqual(schema.field("insert_datetime").type, pa.timestamp("us", tz="UTC"))
        self.assertEqual(schema.field("city").type, pa.string())
        self.assertEqual(schema.field("listing_id").type, pa.int64())
        self.assertEqual(schema.field("bedrooms").type, pa.int64())
        self.assertEqual(schema.field("price_amount").type, pa.float64())
        self.assertEqual(schema.field("thumbnail_url").type, pa.string())

    def test_every_source_listing_has_a_schema(self):
        for module in (c21_scraper, remax_scraper, firmacasas_scraper, alfa_scraper):
            with self.subTest(source=module.__name__):
                schema = schema_for(module.Listing)
                self.assertEqual(schema.field("insert_datetime").type, pa.timestamp("us", tz="UTC"))
                self.assertIn(schema.field("price_amount").type, (pa.int64(), pa.float64()))

    def test_unsupported_type_is_rejected(self):
        @dataclass
        class Bad:
            tags: list[str]

        with self.assertRaises(TypeError):
            schema_for(Bad)


class WriteTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "nested" / "out.parquet"

    def tearDown(self):
        self._tmp.cleanup()

    def test_round_trip_keeps_values_and_types(self):
        rows = [
            _Row("2026-12-14T07:33:56.123456+00:00", "la-paz", 1, 3, 62906.25, None),
            _Row("2026-12-14T07:33:56.123456+00:00", "la-paz", 2, None, None, "https://example.com/a.jpg"),
        ]
        write_parquet(rows, self.path)
        table = pq.read_table(self.path)
        self.assertEqual(table.schema, schema_for(_Row))
        self.assertEqual(table.column("bedrooms").to_pylist(), [3, None])
        self.assertEqual(table.column("price_amount").to_pylist(), [62906.25, None])
        self.assertEqual(
            table.column("insert_datetime").to_pylist()[0],
            datetime(2026, 12, 14, 7, 33, 56, 123456, tzinfo=timezone.utc),
        )

    def test_all_null_column_keeps_declared_type(self):
        rows = [_Row("2026-12-14T07:33:56+00:00", "potosi", 1, None, None, None)]
        write_parquet(rows, self.path)
        schema = pq.read_schema(self.path)
        self.assertEqual(schema.field("bedrooms").type, pa.int64())
        self.assertEqual(schema.field("price_amount").type, pa.float64())

    def test_mistyped_value_fails_instead_of_writing(self):
        rows = [_Row("2026-12-14T07:33:56+00:00", "oruro", 1, "three", None, None)]  # type: ignore[arg-type]
        with self.assertRaises((pa.ArrowInvalid, pa.ArrowTypeError)):
            write_parquet(rows, self.path)
        self.assertFalse(self.path.exists())

    def test_empty_input_is_rejected(self):
        with self.assertRaises(ValueError):
            write_parquet([], self.path)


if __name__ == "__main__":
    unittest.main()
