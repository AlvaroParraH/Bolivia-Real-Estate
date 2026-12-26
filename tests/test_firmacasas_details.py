"""Tests for the Firmacasas listing-detail scraper (made-up data, no network)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import pyarrow.parquet as pq  # noqa: E402

import detail_runner  # noqa: E402
import firmacasas_detail_scraper as details  # noqa: E402
import run_firmacasas_details as runner  # noqa: E402

URL = "https://firmacasas.com/propiedad/71331"
FETCHED_AT = "2026-12-26T12:00:00+00:00"

# Made-up personal data: none of it may reach a record.
SECRETS = ("Persona Inventada", "+591 70000000", "inventada@example.com", "9.99.9.99.9999999", "Llamar al dueño")


def _payload(**overrides):
    payload = {
        "id": 71331,
        "code": "FVCA71331",
        "zone": {"id": 46, "name": "Alpacoma", "city": {"id": 2, "name": "El Alto", "zones": [{"id": 1, "name": "X"}]}},
        "consignee": None,
        "owner": {"id": 9, "full_name": SECRETS[0], "phone": SECRETS[1]},
        "created_by": {"id": 8, "full_name": SECRETS[0], "email": SECRETS[2], "phone": SECRETS[1]},
        "phone": SECRETS[1],
        "folio_number": SECRETS[3],
        "description": f"<p>{SECRETS[4]} {SECRETS[1]}</p>",
        "extras_comments": SECRETS[4],
        "gallery": [
            {"id": 3, "is_banner": False, "file": "https://img.example/3.jpg?X-Amz-Expires=3600&X-Amz-Credential=KEYID", "file_watermark": "https://img.example/3w.jpg"},
            {"id": 2, "is_banner": True, "file": "https://img.example/2.jpg", "file_watermark": "https://img.example/2w.jpg"},
            {"id": 1, "is_banner": False, "file": "https://img.example/1.jpg"},
            {"id": 4, "is_banner": False, "file": "https://img.example/1.jpg"},
        ],
        "features": [{"id": 18, "name": "Sol tarde"}, {"id": 3, "name": "Gas domiciliario"}, {"id": 4, "name": " "}],
        "hasOffer": False,
        "offerPrice": None,
        "price": "2800000.00",
        "address": "Calle Inventada 123",
        "property_category": 1,
        "property_state": 0,
        "property_type": 2,
        "total_area": "260.00",
        "built_surface": "180.50",
        "year_construction": "2015",
        "pre_sale": False,
        "exclusivity": True,
        "contract_end_date": "2026-08-04",
        "latitude": "-16.531204560027213",
        "longitude": "-68.14900193325697",
        "bedrooms": 3,
        "bedrooms_suite": 1,
        "bathrooms": 2,
        "num_parking": 2,
        "project_name": None,
        "created_at": "2026-05-05T19:10:40.245408Z",
        "updated_at": "2026-09-24T12:33:02.110264Z",
        "approved_at": "2026-05-05T22:42:23.999312Z",
        "currency_type": 1,
    }
    payload.update(overrides)
    return payload


def _parse(payload):
    return details.parse_detail(payload, property_id="FVCA71331", url=URL, fetched_at=FETCHED_AT)


class ParseTests(unittest.TestCase):
    def test_keeps_the_listing_fields(self):
        record = _parse(_payload())
        self.assertEqual(record.property_id, "FVCA71331")
        self.assertEqual(record.listing_id, 71331)
        self.assertEqual(record.fetch_status, "ok")
        self.assertEqual((record.property_category, record.operation, record.currency), ("Casa", "Venta", "Bs."))
        self.assertEqual((record.city, record.zone), ("El Alto", "Alpacoma"))
        self.assertAlmostEqual(record.latitude, -16.531204560027213)
        self.assertEqual((record.total_area_m2, record.built_m2, record.year_built), (260.0, 180.5, 2015))
        self.assertEqual((record.bedrooms, record.bedrooms_suite, record.bathrooms, record.parking_spaces), (3, 1, 2, 2))
        self.assertEqual((record.is_pre_sale, record.is_exclusive, record.has_offer), (0, 1, 0))
        self.assertEqual(record.approved_at, "2026-05-05T22:42:23.999312Z")

    def test_no_personal_data_reaches_the_record(self):
        values = json.dumps(asdict(_parse(_payload())), ensure_ascii=False)
        for secret in SECRETS:
            self.assertNotIn(secret, values)

    def test_features_are_a_sorted_list_of_names(self):
        self.assertEqual(json.loads(_parse(_payload()).features_json), ["Gas domiciliario", "Sol tarde"])
        self.assertEqual(_parse(_payload(features=[])).features_json, "[]")
        self.assertIsNone(_parse(_payload(features=None)).features_json)

    def test_photos_banner_first_without_watermark_signature_or_duplicates(self):
        record = _parse(_payload())
        self.assertEqual(
            json.loads(record.photo_urls),
            ["https://img.example/2.jpg", "https://img.example/1.jpg", "https://img.example/3.jpg"],
        )
        self.assertEqual(record.photo_count, 3)

    def test_missing_or_zero_coordinates_are_dropped(self):
        record = _parse(_payload(latitude="0", longitude=None))
        self.assertIsNone(record.latitude)
        self.assertIsNone(record.longitude)

    def test_unknown_codes_are_labelled(self):
        record = _parse(_payload(property_category=99, property_type=None))
        self.assertEqual(record.property_category, "Unknown (99)")
        self.assertIsNone(record.operation)

    def test_code_from_the_api_wins_over_the_requested_id(self):
        record = details.parse_detail(_payload(), property_id="71331", url=URL, fetched_at=FETCHED_AT)
        self.assertEqual(record.property_id, "FVCA71331")


class FetchTests(unittest.TestCase):
    def test_listing_id_from_url(self):
        self.assertEqual(details.listing_id_from_url(URL), 71331)
        for bad in ("https://example.com/propiedad/1", "https://firmacasas.com/propiedades"):
            with self.assertRaises(ValueError):
                details.listing_id_from_url(bad)

    def test_404_becomes_not_found(self):
        error = HTTPError(URL, 404, "Not Found", {}, None)
        with mock.patch.object(details, "urlopen", side_effect=error):
            record = details.fetch_detail("FVCA71331", URL)
        self.assertEqual((record.fetch_status, record.property_id, record.price), ("not_found", "FVCA71331", None))

    def test_other_errors_raise_after_retries(self):
        error = HTTPError(URL, 503, "Unavailable", {}, None)
        with mock.patch.object(details, "urlopen", side_effect=error) as urlopen, mock.patch.object(details.time, "sleep"):
            with self.assertRaises(RuntimeError):
                details.fetch_detail("FVCA71331", URL)
        self.assertEqual(urlopen.call_count, details.DEFAULT_REQUEST_RETRIES)

    def test_requests_the_api_address(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(_payload()).encode()
        with mock.patch.object(details, "urlopen", return_value=response) as urlopen:
            details.fetch_detail("FVCA71331", URL)
        self.assertEqual(urlopen.call_args[0][0].full_url, "https://firmacasas.com/api/properties/property/71331/")

    def test_parquet_types(self):
        records = [_parse(_payload()), details.not_found_detail(property_id="X", url=URL, fetched_at=FETCHED_AT)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "details.parquet"
            detail_runner.write_parquet(records, path)
            table = pq.read_table(path)
        schema = {field.name: str(field.type) for field in table.schema}
        self.assertEqual(schema["insert_datetime"], "timestamp[us, tz=UTC]")
        self.assertEqual((schema["latitude"], schema["parking_spaces"], schema["photo_urls"]), ("double", "int64", "string"))
        self.assertEqual(table.num_rows, 2)


class RunnerTests(unittest.TestCase):
    def test_todo_and_copy_target_the_firmacasas_tables(self):
        sql = " ".join(runner.SOURCE.todo_sql().split()).lower()
        self.assertIn("from bolivia_real_estate.bronze.raw_firmacasas_listings as listings", sql)
        self.assertIn("bolivia_real_estate.bronze.raw_firmacasas_listing_details as details", sql)
        copy = runner.SOURCE.copy_sql()
        self.assertTrue(copy.startswith("COPY INTO BOLIVIA_REAL_ESTATE.BRONZE.RAW_FIRMACASAS_LISTING_DETAILS ("))
        self.assertIn("/firmacasas_details/", copy)

    def test_copy_lists_every_record_field(self):
        copy = runner.SOURCE.copy_sql()
        for field in details.fields(details.FirmacasasListingDetail):
            self.assertIn(f"$1:{field.name}::", copy)

    def test_explicit_url_uses_the_numeric_id(self):
        self.assertEqual(detail_runner.todo_from_urls(runner.SOURCE, [URL]), [("71331", URL)])


if __name__ == "__main__":
    unittest.main()
