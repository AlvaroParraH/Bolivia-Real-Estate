"""RE/MAX city comes from the structured location, not from guessing the slug (no network)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import remax_scraper  # noqa: E402


def _row(slug: str, city: str | None, zone: str = "Centro") -> dict:
    location = {"zone": {"name": zone}}
    if city is not None:
        location["city"] = {"name": city}
    return {
        "slug": slug,
        "location": location,
        "listing_information": {"subtype_property": {"name": "Casa"}},
        "transaction_type": {"name": "Venta"},
        "price": {"price_in_dollars": 100000},
    }


def _cities(*rows: dict, fallback: str = "unknown") -> list[str]:
    records = remax_scraper._extract_records_from_listings_data({"data": list(rows)})
    listings = remax_scraper._records_to_listings(records, set(), fallback, "2026-12-14T00:00:00+00:00")
    return [listing.city for listing in listings]


class RemaxCityTests(unittest.TestCase):
    def test_slugs_that_produced_wrong_cities_now_use_the_location(self):
        # Seen in the 2026-12-13 batch as cities 'anticretico', 'penthouse', 'el', 'santa'.
        cases = {
            "anticretico-departamento-equipetrol-120010001-5": ("Santa Cruz de la Sierra", "santa-cruz-de-la-sierra"),
            "venta-penthouse-sopocachi-120020002-7": ("La Paz", "la-paz"),
            "venta-terreno-el-torno-120033060-96": ("El Torno", "el-torno"),
            "venta-terreno-santa-rosa-del-sara-120045100-32": ("Santa Rosa del Sara", "santa-rosa-del-sara"),
        }
        for slug, (city_name, expected) in cases.items():
            with self.subTest(slug=slug):
                self.assertEqual(_cities(_row(slug, city_name)), [expected])

    def test_accents_and_spaces_are_normalized(self):
        self.assertEqual(_cities(_row("venta-casa-a-1-1", "Potosí")), ["potosi"])
        self.assertEqual(_cities(_row("venta-casa-b-1-2", "Colpa Bélgica")), ["colpa-belgica"])
        self.assertEqual(_cities(_row("venta-casa-c-1-3", "San José de Chiquitos")), ["san-jose-de-chiquitos"])

    def test_location_wins_over_a_city_inside_the_slug(self):
        # The slug mentions La Paz but the listing is located in El Alto.
        self.assertEqual(_cities(_row("venta-casa-la-paz-120010003-1", "El Alto")), ["el-alto"])

    def test_without_city_a_known_slug_city_is_used(self):
        self.assertEqual(_cities(_row("venta-casa-cochabamba-120010004-1", None)), ["cochabamba"])

    def test_without_city_an_unknown_first_word_is_not_a_city(self):
        self.assertEqual(_cities(_row("anticretico-penthouse-centro-120010005-1", None)), ["unknown"])
        self.assertEqual(_cities(_row("anticretico-penthouse-centro-120010005-2", None), fallback="la-paz"), ["la-paz"])


if __name__ == "__main__":
    unittest.main()
