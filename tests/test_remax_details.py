"""Tests for the RE/MAX listing-detail scraper (made-up data, no network)."""

from __future__ import annotations

import html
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
import remax_detail_scraper as details  # noqa: E402
import run_remax_details as runner  # noqa: E402

SLUG = "venta-casa-santa-cruz-de-la-sierra-este-120033086-140"
URL = f"https://remax.bo/propiedad/{SLUG}"
FETCHED_AT = "2026-12-26T12:00:00+00:00"

# Made-up personal data: none of it may reach a record.
SECRETS = ("Agente Inventado", "+591 70000001", "agente@example.com", "LIC-0000", "Oficina Inventada", "REG-12345")


def _listing(**overrides):
    agent_user = {"first_name": "Agente", "last_name": "Inventado", "name_to_show": SECRETS[0],
                  "phone_number": SECRETS[1], "email": SECRETS[2]}
    listing = {
        "id": 65036,
        "MLSID": "120033086-140",
        "title": "Casa de ejemplo",
        "description_website": f"Llame a {SECRETS[0]} al {SECRETS[1]}",
        "marketing_description": SECRETS[2],
        "property_registration_number": SECRETS[5],
        "date_of_listing": "2026-08-15",
        "contract_end_date": "2027-02-15",
        "cancellation_date": None,
        "first_upload_date": None,
        "hidden_price": False,
        "is_published": 1,
        "agent_id": 77,
        "created_at": "2026-08-15T11:30:30.000000Z",
        "updated_at": "2026-08-15T12:37:39.000000Z",
        "quality_score": 85,
        "status_listing": {"id": 2, "name": "Activa"},
        "transaction_type": {"id": 1, "name": "Venta"},
        "contract_type": {"id": 1, "name": "Exclusivo"},
        "area": {"id": 2, "name": "Residencial"},
        "features": [{"id": 5, "name": "Piscina"}, {"id": 9, "name": "Parqueo"}, {"id": 5, "name": "Piscina"}],
        "multimedias": [
            {"id": 1, "link": "https://intramax.example/a.webp", "large_url": "https://intramax.example/a-large.webp"},
            {"id": 2, "link": "https://intramax.example/b.webp", "large_url": None},
            {"id": 3, "link": "listings/relative.webp"},
        ],
        "prices": {"amount": 64300, "currency_id": 2, "price_in_bolivianos": 751024, "price_in_dollars": 64300,
                   "exchange_rate_amount": 11.68},
        "listing_information": {"number_bedrooms": 3, "number_bathrooms": 2,
                                "subtype_property": {"id": 161, "name": "Casa"}},
        "agents": [{"id": 77, "license_number": SECRETS[3], "office": {"name": SECRETS[4]}, "user": agent_user}],
        "location": {
            "show_addres_on_website": True,
            "latitude": "-17.79515287",
            "longitude": "-63.08851719",
            "zone": {"name": "Este"},
            "city": {"name": "Santa Cruz de la Sierra", "province": {"name": "Andrés Ibáñez"}},
        },
    }
    listing.update(overrides)
    return listing


def _page(listing):
    data = {"component": "Listing/Show", "props": {"listing": listing, "agent": {"name": SECRETS[0]}}}
    return f'<html><body><div id="app" data-page="{html.escape(json.dumps(data))}"></div></body></html>'


def _parse(listing):
    return details.parse_detail(listing, property_id=SLUG, url=URL, fetched_at=FETCHED_AT)


class ParseTests(unittest.TestCase):
    def test_keeps_the_listing_fields(self):
        record = _parse(_listing())
        self.assertEqual((record.listing_id, record.mls_id, record.listing_status), (65036, "120033086-140", "Activa"))
        self.assertEqual((record.operation, record.property_subtype, record.area_type), ("Venta", "Casa", "Residencial"))
        self.assertEqual((record.city, record.province, record.zone), ("Santa Cruz de la Sierra", "Andrés Ibáñez", "Este"))
        self.assertAlmostEqual(record.longitude, -63.08851719)
        self.assertEqual((record.bedrooms, record.bathrooms), (3, 2))
        self.assertEqual((record.price_usd, record.price_bob, record.exchange_rate), (64300.0, 751024.0, 11.68))
        self.assertEqual((record.is_published, record.is_price_hidden, record.quality_score), (1, 0, 85))
        self.assertEqual((record.listed_on, record.contract_end_on), ("2026-08-15", "2027-02-15"))

    def test_no_personal_data_reaches_the_record(self):
        values = json.dumps(asdict(_parse(_listing())), ensure_ascii=False)
        for secret in SECRETS:
            self.assertNotIn(secret, values)

    def test_features_are_a_sorted_list_of_unique_names(self):
        self.assertEqual(json.loads(_parse(_listing()).features_json), ["Parqueo", "Piscina"])
        self.assertEqual(_parse(_listing(features=[])).features_json, "[]")

    def test_photos_prefer_the_large_version_and_skip_relative_links(self):
        record = _parse(_listing())
        self.assertEqual(
            json.loads(record.photo_urls), ["https://intramax.example/a-large.webp", "https://intramax.example/b.webp"]
        )
        self.assertEqual(record.photo_count, 2)

    def test_hidden_address_drops_the_coordinates(self):
        location = dict(_listing()["location"], show_addres_on_website=False)
        record = _parse(_listing(location=location))
        self.assertIsNone(record.latitude)
        self.assertIsNone(record.longitude)
        self.assertEqual(record.zone, "Este")


class PageTests(unittest.TestCase):
    def test_extracts_the_listing_from_the_page(self):
        self.assertEqual(details.extract_listing(_page(_listing()))["id"], 65036)

    def test_page_without_listing_data_is_an_error(self):
        with self.assertRaises(ValueError):
            details.extract_listing("<html><body>Hola</body></html>")
        with self.assertRaises(ValueError):
            details.extract_listing(_page(None))

    def test_property_id_from_url(self):
        self.assertEqual(details.property_id_from_url(URL), SLUG)
        for bad in ("https://example.com/propiedad/x", "https://remax.bo/search/venta/casa/", "https://remax.bo/propiedad/"):
            with self.assertRaises(ValueError):
                details.property_id_from_url(bad)

    def test_404_becomes_not_found(self):
        error = HTTPError(URL, 404, "Not Found", {}, None)
        with mock.patch.object(details, "urlopen", side_effect=error):
            record = details.fetch_detail(SLUG, URL)
        self.assertEqual((record.fetch_status, record.property_id, record.price_usd), ("not_found", SLUG, None))

    def test_page_without_data_is_retried_then_raises(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b"<html></html>"
        with mock.patch.object(details, "urlopen", return_value=response) as urlopen, mock.patch.object(details.time, "sleep"):
            with self.assertRaises(RuntimeError):
                details.fetch_detail(SLUG, URL)
        self.assertEqual(urlopen.call_count, details.DEFAULT_REQUEST_RETRIES)

    def test_fetch_parses_a_page(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = _page(_listing()).encode()
        with mock.patch.object(details, "urlopen", return_value=response):
            record = details.fetch_detail(SLUG, URL)
        self.assertEqual((record.fetch_status, record.mls_id), ("ok", "120033086-140"))

    def test_parquet_types(self):
        records = [_parse(_listing()), details.not_found_detail(property_id="x", url=URL, fetched_at=FETCHED_AT)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "details.parquet"
            detail_runner.write_parquet(records, path)
            table = pq.read_table(path)
        schema = {field.name: str(field.type) for field in table.schema}
        self.assertEqual((schema["latitude"], schema["quality_score"], schema["photo_urls"]), ("double", "int64", "string"))
        self.assertEqual(table.num_rows, 2)


class RunnerTests(unittest.TestCase):
    def test_todo_and_copy_target_the_remax_tables(self):
        sql = " ".join(runner.SOURCE.todo_sql().split()).lower()
        self.assertIn("from bolivia_real_estate.bronze.raw_remax_listings as listings", sql)
        self.assertIn("bolivia_real_estate.bronze.raw_remax_listing_details as details", sql)
        copy = runner.SOURCE.copy_sql()
        self.assertTrue(copy.startswith("COPY INTO BOLIVIA_REAL_ESTATE.BRONZE.RAW_REMAX_LISTING_DETAILS ("))
        self.assertIn("/remax_details/", copy)

    def test_copy_lists_every_record_field(self):
        copy = runner.SOURCE.copy_sql()
        for field in details.fields(details.RemaxListingDetail):
            self.assertIn(f"$1:{field.name}::", copy)

    def test_explicit_url_uses_the_slug(self):
        self.assertEqual(detail_runner.todo_from_urls(runner.SOURCE, [URL]), [(SLUG, URL)])


if __name__ == "__main__":
    unittest.main()
