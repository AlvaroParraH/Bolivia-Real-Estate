"""Tests for authorized ALFA listing-detail extraction (synthetic data; no network)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import asdict, fields
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import pyarrow.parquet as pq  # noqa: E402

import alfa_detail_scraper as details  # noqa: E402
import detail_runner  # noqa: E402
import run_alfa_details as runner  # noqa: E402

SLUG = "casa-ejemplo"
URL = f"https://alfa.bo/propiedades/{SLUG}"
FETCHED_AT = "2026-12-26T12:00:00+00:00"
PRIVATE_VALUES = ("Agente Inventado", "+591 70000001", "agente@example.com", "Oficina Inventada")
PHOTO = "https://alfa.bo/storage/cache/1200/propiedades/123/imagens/casa.webp"


def _page(*, canonical: str = URL, include_listing: bool = True) -> str:
    jsonld = {
        "@context": "https://schema.org",
        "@type": "RealEstateListing",
        "url": URL,
        "name": "Casa en Venta",
        "description": f"Contacte a {PRIVATE_VALUES[0]} {PRIVATE_VALUES[1]} {PRIVATE_VALUES[2]}",
        "datePosted": "2026-12-20",
        "dateModified": "2026-12-21T09:30:00Z",
        "image": [PHOTO, PHOTO],
        "offers": {
            "price": "125000",
            "priceCurrency": "USD",
            "businessFunction": "http://purl.org/goodrelations/v1#Sell",
            "availability": "https://schema.org/InStock",
        },
        "address": {
            "@type": "PostalAddress",
            "streetAddress": "Av. Ejemplo 123",
            "addressLocality": "Santa Cruz de la Sierra",
            "addressRegion": "Santa Cruz",
        },
        "geo": {"latitude": "-17.78", "longitude": "-63.18"},
        "amenityFeature": [{"name": "Jardín", "value": True}],
        "agent": {"name": PRIVATE_VALUES[0], "telephone": PRIVATE_VALUES[1], "email": PRIVATE_VALUES[2]},
    }
    script = f'<script type="application/ld+json">{json.dumps(jsonld)}</script>' if include_listing else ""
    return f"""
    <html><head><link rel="canonical" href="{canonical}"></head><body>
      {script}
      <h1>Casa en Venta</h1>
      <a href="/propiedades?tipo_inmueble=Casa">Casa</a>
      <form id="property-contact-form" data-property-ref="ALFA-123"></form>
      <div id="single-property-map" data-lat="-17.78" data-lng="-63.18"
           data-location="Av. Ejemplo 123, Equipetrol, Santa Cruz de la Sierra, Santa Cruz"></div>
      <h3>Características del Inmueble</h3>
      <h4>Información General</h4>
      <div class="flex items-center justify-between"><div><span>Subtipo Inmueble</span></div><div><span>Casa estándar</span></div></div>
      <div class="flex items-center justify-between"><div><span>Piso / Nivel</span></div><div><span>piso 2</span></div></div>
      <div class="items-center justify-between"><span>Ascensor</span><div><svg></svg></div></div>
      <h4>Superficies</h4>
      <div class="items-center justify-between"><span>Superficie de terreno</span><span>300 m²</span></div>
      <div class="items-center justify-between"><span>Habitaciones</span><span>3</span></div>
      <div class="items-center justify-between"><span>Baños</span><span>2</span></div>
      <div class="items-center justify-between"><span>Estado de conservación</span><span>Buen estado</span></div>
      <h4>Seguridad y Control</h4>
      <div class="items-center justify-between"><span>Cámaras CCTV</span><div><svg></svg></div></div>
      <h3>Datos del anunciante</h3>
      <div class="items-center justify-between"><span>Habitaciones</span><span>99</span></div>
      <h3>Amenidades</h3><ul><li>Piscina</li><li>Jardín</li></ul>
      <h3>Propiedades Similares</h3><ul><li>Agente Inventado</li></ul>
      <div>{PRIVATE_VALUES[1]} {PRIVATE_VALUES[2]} {PRIVATE_VALUES[3]}</div>
    </body></html>
    """


def _parse(page: str | None = None):
    return details.parse_detail_html(page or _page(), property_id=SLUG, url=URL, fetched_at=FETCHED_AT)


class ParseTests(unittest.TestCase):
    def test_extracts_allowlisted_listing_fields(self):
        record = _parse()
        self.assertEqual((record.fetch_status, record.listing_code), ("ok", "ALFA-123"))
        self.assertEqual(record.listing_status, "InStock")
        self.assertEqual((record.property_type, record.operation), ("Casa", "Venta"))
        self.assertEqual((record.property_subtype, record.floor_number), ("Casa estándar", 2))
        self.assertEqual((record.currency, record.price_amount), ("USD", 125000.0))
        self.assertEqual((record.department, record.city, record.zone), ("Santa Cruz", "Santa Cruz de la Sierra", "Equipetrol"))
        self.assertEqual(record.address, "Av. Ejemplo 123")
        self.assertEqual((record.latitude, record.longitude), (-17.78, -63.18))
        self.assertEqual((record.land_m2, record.bedrooms, record.bathrooms), (300.0, 3, 2))
        self.assertEqual(record.condition, "Buen estado")
        self.assertEqual((record.listed_on, record.updated_at), ("2026-12-20", "2026-12-21"))
        self.assertEqual(json.loads(record.features_json), ["Ascensor", "Cámaras CCTV", "Jardín", "Piscina"])
        self.assertEqual((record.photo_count, json.loads(record.photo_urls)), (1, [PHOTO]))

    def test_excludes_contact_office_and_description_values(self):
        serialized = json.dumps(asdict(_parse()), ensure_ascii=False)
        for private_value in PRIVATE_VALUES:
            self.assertNotIn(private_value, serialized)
        self.assertNotIn("Contacte a", serialized)

    def test_date_formats_are_normalized(self):
        self.assertEqual(details._date_text("20/12/2026"), "2026-12-20")
        self.assertEqual(details._date_text("21-12-2026"), "2026-12-21")

    def test_mismatched_canonical_url_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Saved page is for"):
            _parse(_page(canonical="https://alfa.bo/propiedades/otra-casa"))

    def test_listing_url_must_match_property_id_and_honeypots_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "does not match URL"):
            details.parse_detail_html(_page(), property_id="otra-casa", url=URL, fetched_at=FETCHED_AT)
        with self.assertRaisesRegex(ValueError, "honeypot"):
            details.property_id_from_url("https://alfa.bo/propiedades/verificacion-catalogo-00")

    def test_unrecognized_page_fails_but_not_found_page_is_recorded(self):
        with self.assertRaisesRegex(ValueError, "no ALFA listing structured data"):
            _parse(_page(include_listing=False))
        not_found = _page(include_listing=False).replace("<h1>Casa en Venta</h1>", "<h1>Página no encontrada</h1>")
        record = _parse(not_found)
        self.assertEqual(record.fetch_status, "not_found")

    def test_non_listing_gallery_photos_are_not_added(self):
        page = _page().replace(
            "<h3>Propiedades Similares</h3><ul><li>Agente Inventado</li></ul>",
            f'<h3>Propiedades Similares</h3><img src="{PHOTO.replace("casa.webp", "similar.webp")}">',
        )
        self.assertEqual(json.loads(_parse(page).photo_urls), [PHOTO])

    def test_extracts_photos_from_fotos_directory(self):
        photo = "https://x.alfa.bo/storage/cache/1200/propiedades/123/fotos/casa.jpeg"
        record = _parse(_page().replace(PHOTO, photo))
        self.assertEqual((record.photo_count, json.loads(record.photo_urls)), (1, [photo]))
        self.assertEqual(
            details._image_values([photo.replace("x.alfa.bo", "other.example"), photo.replace("/123/", "/no-id/")]),
            [],
        )

    def test_page_without_photos_is_accepted_only_with_matching_canonical_and_price_or_location(self):
        no_photos = _page().replace(json.dumps([PHOTO, PHOTO]), "[]")
        record = _parse(no_photos)
        self.assertEqual((record.fetch_status, record.photo_count, record.photo_urls), ("ok", 0, None))
        no_canonical = no_photos.replace(f'<link rel="canonical" href="{URL}">', "")
        with self.assertRaisesRegex(ValueError, "no structured listing photos"):
            _parse(no_canonical)

    def test_parquet_schema_matches_record(self):
        records = [_parse(), details.not_found_detail(property_id=SLUG, url=URL, fetched_at=FETCHED_AT)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "details.parquet"
            detail_runner.write_parquet(records, path)
            table = pq.read_table(path)
        schema = {field.name: str(field.type) for field in table.schema}
        self.assertEqual(schema["insert_datetime"], "timestamp[us, tz=UTC]")
        self.assertEqual(schema["latitude"], "double")
        self.assertEqual(schema["features_json"], "string")
        self.assertEqual(table.num_rows, 2)
        self.assertEqual(set(schema), {field.name for field in fields(details.AlfaListingDetail)})


class FetchTests(unittest.TestCase):
    def test_404_is_recorded_and_forbidden_access_stops_without_retry(self):
        not_found = HTTPError(URL, 404, "Not Found", {}, None)
        with mock.patch.object(details, "urlopen", side_effect=not_found):
            record = details.fetch_detail(SLUG, URL)
        self.assertEqual((record.fetch_status, record.property_id), ("not_found", SLUG))

        denied = HTTPError(URL, 403, "Forbidden", {}, None)
        with mock.patch.object(details, "urlopen", side_effect=denied) as urlopen:
            with self.assertRaisesRegex(RuntimeError, "denied access"):
                details.fetch_detail(SLUG, URL)
        urlopen.assert_called_once()

    def test_transient_failure_waits_at_least_five_seconds_before_retry(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = _page().encode()
        timeout = TimeoutError("temporary failure")
        with (
            mock.patch.object(details, "urlopen", side_effect=[timeout, response]),
            mock.patch.object(details.time, "sleep") as sleep,
        ):
            record = details.fetch_detail(SLUG, URL)
        self.assertEqual(record.fetch_status, "ok")
        sleep.assert_called_once()
        self.assertGreaterEqual(sleep.call_args.args[0], 5)

    def test_runner_pause_is_never_shorter_than_one_second(self):
        with mock.patch.object(details.random, "randint", return_value=details.DEFAULT_MIN_DELAY_MS), mock.patch.object(
            details.time, "sleep"
        ) as sleep:
            details.polite_pause()
        sleep.assert_called_once_with(1)


class RunnerTests(unittest.TestCase):
    def test_property_id_validation_and_explicit_urls(self):
        self.assertEqual(details.property_id_from_url(URL), SLUG)
        for invalid in (
            "https://alfa.bo/propiedades",
            "https://alfa.bo.evil.example/propiedades/casa-ejemplo",
            "https://user@alfa.bo/propiedades/casa-ejemplo",
            "https://alfa.bo:8443/propiedades/casa-ejemplo",
            "https://alfa.bo/propiedades/casa/ejemplo",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                details.property_id_from_url(invalid)
        self.assertEqual(detail_runner.todo_from_urls(runner.SOURCE, [URL, URL]), [(SLUG, URL)])

    def test_runner_and_copy_use_alfa_details_table_and_every_record_field(self):
        todo_sql = " ".join(runner.SOURCE.todo_sql().split()).lower()
        self.assertIn("raw_alfa_listings as listings", todo_sql)
        self.assertIn("raw_alfa_listing_details", todo_sql)
        copy_sql = runner.SOURCE.copy_sql()
        self.assertTrue(copy_sql.startswith("COPY INTO BOLIVIA_REAL_ESTATE.BRONZE.RAW_ALFA_LISTING_DETAILS ("))
        self.assertIn("/alfa_details/", copy_sql)
        ddl = (
            Path(__file__).resolve().parents[1]
            / "infra/snowflake/migrations/bronze/tables/raw_alfa_listing_details.sql"
        ).read_text(encoding="utf-8")
        for field in fields(details.AlfaListingDetail):
            self.assertIn(f"$1:{field.name}::", copy_sql)
            self.assertRegex(ddl, rf"(?m)^\s*{field.name.upper()}\s+")

    def test_runner_checks_robots_before_its_first_detail_request(self):
        fetch = runner._authorized_fetcher()
        with (
            mock.patch.object(runner, "assert_allowed_by_robots") as robots,
            mock.patch.object(runner, "polite_pause") as pause,
            mock.patch.object(runner, "fetch_detail", return_value="record") as fetch_detail,
        ):
            self.assertEqual(fetch(SLUG, URL), "record")
            fetch(SLUG, URL)
        robots.assert_called_once_with([URL])
        pause.assert_called_once_with()
        self.assertEqual(fetch_detail.call_count, 2)


if __name__ == "__main__":
    unittest.main()
