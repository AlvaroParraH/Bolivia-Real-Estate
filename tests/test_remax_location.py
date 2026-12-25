"""RE/MAX structured location fields: address, zone, province and coordinates (no network)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import parquet_export  # noqa: E402
import remax_scraper  # noqa: E402


def _row(location: dict) -> dict:
    # Shape of one entry of listingsData.data on a remax.bo search page.
    return {
        "slug": "venta-casa-villa-busch-120010001-1",
        "location": location,
        "listing_information": {"subtype_property": {"name": "Casa"}},
        "transaction_type": {"name": "Venta"},
        "price": {"price_in_dollars": 150000},
    }


def _listing(location: dict) -> remax_scraper.Listing:
    records = remax_scraper._extract_records_from_listings_data({"data": [_row(location)]})
    listings = remax_scraper._records_to_listings(records, set(), "unknown", "2026-12-25T00:00:00+00:00")
    return listings[0]


class RemaxLocationTests(unittest.TestCase):
    def test_full_location_is_kept(self):
        listing = _listing(
            {
                "first_address": "Pasaje A, entre Av. Grover Suárez y Av. Beijing",
                "second_address": None,
                "latitude": "-17.39500573",
                "longitude": "-66.18561566",
                "zone": {"name": "Villa Busch"},
                "city": {"name": "Cochabamba", "province": {"name": "Cercado(Cb)"}},
            }
        )
        self.assertEqual(listing.address, "Pasaje A, entre Av. Grover Suárez y Av. Beijing")
        self.assertEqual(listing.zone, "Villa Busch")
        self.assertEqual(listing.province, "Cercado(Cb)")
        self.assertEqual(listing.city, "cochabamba")
        self.assertAlmostEqual(listing.latitude, -17.39500573)
        self.assertAlmostEqual(listing.longitude, -66.18561566)
        self.assertEqual(listing.location, "Villa Busch, Cochabamba")

    def test_second_address_is_appended(self):
        listing = _listing({"first_address": "Calle 1", "second_address": "Edificio Sol", "city": {"name": "La Paz"}})
        self.assertEqual(listing.address, "Calle 1, Edificio Sol")

    def test_missing_or_invalid_values_become_none(self):
        listing = _listing({"latitude": "", "longitude": "abc", "city": {"name": "La Paz"}})
        self.assertIsNone(listing.address)
        self.assertIsNone(listing.zone)
        self.assertIsNone(listing.province)
        self.assertIsNone(listing.latitude)
        self.assertIsNone(listing.longitude)

    def test_zero_coordinates_are_not_a_location(self):
        listing = _listing({"latitude": "0", "longitude": 0, "city": {"name": "La Paz"}})
        self.assertIsNone(listing.latitude)
        self.assertIsNone(listing.longitude)

    def test_parquet_schema_types(self):
        schema = parquet_export.schema_for(remax_scraper.Listing)
        self.assertEqual(str(schema.field("latitude").type), "double")
        self.assertEqual(str(schema.field("longitude").type), "double")
        for name in ("address", "zone", "province"):
            self.assertEqual(str(schema.field(name).type), "string")


if __name__ == "__main__":
    unittest.main()
