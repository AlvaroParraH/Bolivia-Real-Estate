"""Unit tests for the ALFA (alfa.bo) card and results-page parsing (no network access)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import alfa_scraper  # noqa: E402


def _card(slug: str, *parts: str, image: str = "https://x.alfa.bo/storage/cache/800/propiedades/1/imagens/a.jpg") -> str:
    """Build a card shaped like the site's PropertyCard markup."""
    spans = "".join(f"<span>{part}</span>" for part in parts)
    return (
        f'<article class="group"><div><a href="/propiedades/{slug}"><img src="{image}" alt=""></a>'
        f"{spans}</div></article>"
    )


class ParseNumberTest(unittest.TestCase):
    def test_bolivianos_use_dot_thousands(self) -> None:
        self.assertEqual(alfa_scraper.parse_number("1.555.000"), 1555000.0)
        self.assertEqual(alfa_scraper.parse_number("2.500"), 2500.0)

    def test_dollars_use_comma_thousands(self) -> None:
        self.assertEqual(alfa_scraper.parse_number("149,800"), 149800.0)
        self.assertEqual(alfa_scraper.parse_number("1,400,000"), 1400000.0)

    def test_prices_with_cents(self) -> None:
        self.assertEqual(alfa_scraper.parse_number("62,906.25"), 62906.25)
        self.assertEqual(alfa_scraper.parse_number("89,614.8"), 89614.8)
        self.assertEqual(alfa_scraper.parse_number("1.234.567,50"), 1234567.5)

    def test_areas_use_dot_decimals(self) -> None:
        self.assertEqual(alfa_scraper.parse_number("203.37 m²"), 203.37)
        self.assertEqual(alfa_scraper.parse_number("42.00 m²"), 42.0)

    def test_missing(self) -> None:
        self.assertIsNone(alfa_scraper.parse_number("Consultar detalles"))
        self.assertIsNone(alfa_scraper.parse_number(None))


class ParseCardTest(unittest.TestCase):
    def _parse(self, html: str) -> alfa_scraper.Listing:
        listing = alfa_scraper.parse_card(html, property_type="Casa", insert_datetime="2026-12-14T00:00:00+00:00")
        assert listing is not None
        return listing

    def test_single_operation_card(self) -> None:
        listing = self._parse(
            _card(
                "casa-santa-cruz-andres-ibanez-2629-82",
                "Anticrético", "Bs", "95.000", "Casa en Santa Cruz", "La Guardia, Santa Cruz",
                "2 hab · 1 baño · 360.00 m²",
            )
        )
        self.assertEqual(listing.property_id, "casa-santa-cruz-andres-ibanez-2629-82")
        self.assertEqual(listing.transaction_type, "Anticrético")
        self.assertEqual((listing.price_text, listing.price_amount, listing.currency), ("Bs 95.000", 95000.0, "BOB"))
        self.assertEqual((listing.title, listing.location, listing.city), ("Casa en Santa Cruz", "La Guardia, Santa Cruz", "santa-cruz"))
        self.assertEqual((listing.bedrooms, listing.bathrooms, listing.area_m2), (2, 1, 360.0))
        self.assertEqual(listing.url, "https://alfa.bo/propiedades/casa-santa-cruz-andres-ibanez-2629-82")

    def test_sale_and_rent_card_keeps_both_prices(self) -> None:
        listing = self._parse(
            _card(
                "galpon-o-local-industrial-cochabamba-cercado-bella-vista-2540-109",
                "Venta / Alquiler", "Venta:", "Bs", "5.250.000", "Alquiler:", "Bs", "25.000",
                "Galpon o local industrial en Cochabamba", "Cochabamba, Cochabamba", "1 baño",
            )
        )
        self.assertEqual(listing.transaction_type, "Venta / Alquiler")
        self.assertEqual(listing.price_text, "Venta: Bs 5.250.000 | Alquiler: Bs 25.000")
        self.assertEqual((listing.price_amount, listing.currency), (5250000.0, "BOB"))
        self.assertEqual(listing.title, "Galpon o local industrial en Cochabamba")
        self.assertEqual(listing.city, "cochabamba")
        self.assertEqual((listing.bedrooms, listing.bathrooms, listing.area_m2), (None, 1, None))

    def test_features_without_details(self) -> None:
        listing = self._parse(
            _card("departamento-x-1-1", "Venta", "$", "86,250", "SKY INFINITY",
                  "Santa Cruz de la Sierra, Santa Cruz", "Consultar detalles")
        )
        self.assertEqual((listing.price_amount, listing.currency), (86250.0, "USD"))
        self.assertEqual((listing.bedrooms, listing.bathrooms, listing.area_m2), (None, None, None))

    def test_accented_department_is_slugified(self) -> None:
        listing = self._parse(_card("casa-potosi-x-1-2", "Venta", "$", "50,000", "Casa", "Potosí, Potosí"))
        self.assertEqual(listing.city, "potosi")

    def test_placeholder_image_is_dropped(self) -> None:
        listing = self._parse(_card("casa-x-1-3", "Venta", "$", "1", "Casa", "Oruro, Oruro", image="/logo.png"))
        self.assertIsNone(listing.thumbnail_url)

    def test_card_without_link_is_skipped(self) -> None:
        self.assertIsNone(alfa_scraper.parse_card("<article><span>Venta</span></article>", property_type="Casa", insert_datetime=""))


class ParseResultsPageTest(unittest.TestCase):
    def _page(self, cards: list[str], total: int | None, pages: list[int]) -> str:
        indicator = f"<!-- Indicador de Resultados --><p>{total} propiedades encontradas</p>" if total is not None else ""
        links = "".join(f'<a href="/propiedades?tipo_inmueble_id=1&amp;page={page}">{page}</a>' for page in pages)
        return (
            '<link rel="canonical" href="https://alfa.bo/propiedades?page=999">'
            f"{indicator}{alfa_scraper.GRID_START_MARKER}{''.join(cards)}"
            f"{alfa_scraper.GRID_END_MARKER}<nav>{links}</nav><footer>page=888</footer>"
        )

    def test_reads_cards_total_and_last_page(self) -> None:
        cards = [_card(f"casa-x-1-{n}", "Venta", "$", "1", "Casa", "Oruro, Oruro") for n in range(3)]
        found, total, last_page = alfa_scraper.parse_results_page(self._page(cards, 2077, [1, 2, 3, 4, 5, 174, 2]))
        self.assertEqual(len(found), 3)
        self.assertEqual(total, 2077)
        self.assertEqual(last_page, 174)  # canonical/footer page numbers are ignored

    def test_carousel_view_has_no_grid(self) -> None:
        self.assertEqual(alfa_scraper.parse_results_page("<main>carousel</main>"), ([], None, None))

    def test_search_urls(self) -> None:
        self.assertEqual(alfa_scraper.build_search_url(3), "https://alfa.bo/propiedades?tipo_inmueble_id=3")
        self.assertEqual(alfa_scraper.build_search_url(3, 2), "https://alfa.bo/propiedades?tipo_inmueble_id=3&page=2")
        self.assertEqual(
            alfa_scraper.build_search_url(1, 3, {"departamento_id": 3, "precio_min": 0, "precio_max": 100000}),
            "https://alfa.bo/propiedades?tipo_inmueble_id=1&departamento_id=3&precio_min=0&precio_max=100000&page=3",
        )

    def test_types_cover_the_site_filter(self) -> None:
        self.assertEqual(alfa_scraper.DEFAULT_TYPE_IDS, (1, 2, 3, 4, 5, 6, 7))


if __name__ == "__main__":
    unittest.main()
