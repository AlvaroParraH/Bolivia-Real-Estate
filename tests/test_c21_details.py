"""C21 listing details: field allow-list, privacy flags, photos, checklist, 404s and the runner helpers (no network)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import pyarrow.parquet as pq  # noqa: E402

import c21_detail_scraper as details  # noqa: E402
import detail_runner  # noqa: E402
import run_c21_details as runner  # noqa: E402

URL = "https://c21.com.bo/propiedad/132780_casa-de-ejemplo"
FETCHED_AT = "2026-12-26T12:00:00+00:00"

# Made-up personal data: none of it may reach a record.
FAKE_AGENT = {
    "u2NombreAsesor": "Agente Ejemplo",
    "u2EmailAsesor": "agente@example.com",
    "u2TelMovil": "70000001",
    "usuaemail": "usuario@example.com",
    "whatsapp": "70000002",
    "a2Celular": "70000003",
    "telefonoOfna": "70000004",
    "nombreOfna": "Oficina Ejemplo",
    "descripcion": "Llame al 70000005",
}


def _campos(*campos: dict) -> str:
    return json.dumps({"campos": list(campos)})


def _payload(**entity_overrides) -> dict:
    entity = {
        "id": 132780,
        "status": "enPromocion",
        "enInternet": True,
        "tipoPropiedad": "habitacional",
        "subtipoPropiedad": "casa",
        "tipoOperacion": "venta",
        "estado": "Oruro",
        "municipio": "Sur",
        "calle": "Calle Ejemplo entre Av. Uno",
        "numero": "17",
        "ocultarCalleInternet": False,
        "ocultarNumeroInternet": False,
        "ocultarMapaInternet": 0,
        "lat": "-17.9741749",
        "lon": "-67.1345234",
        "m2T": "375",
        "m2C": "276.5",
        "recamaras": "4",
        "banios": "1",
        "mediosBanios": None,
        "ambientes": 4,
        "estacionamientos": "6",
        "nivelesConstruidos": "2",
        "edad": 2023,
        "calidadConstruccion": "Media Alta",
        "edoConservacion": "Muy Bueno",
        "tipoPiso": "CERAMICA Y PARQUET",
        "cocina": "cocineta",
        "cuotaMantenimiento": "160",
        "dias": 16,
        "diasModificacion": 16,
        "fechaModificacion": {"date": "2026-12-10 15:58:41.000000", "timezone_type": 3, "timezone": "UTC"},
        "fechaUltimaRemodelacion": None,
        "caracteristicasJSON": _campos(
            {"nombre": "albercaPrivada", "tipo": "checkbox", "valor": True},
            {"nombre": "jacuzzi", "tipo": "checkbox", "valor": False},
            {"nombre": "tipoOrientacion", "tipo": "choice", "valor": "sur"},
            {"nombre": "anioConstruccion", "tipo": "integer", "valor": 2018},
            {"nombre": "estiloConstruccion", "tipo": "input", "valor": "  "},
            {"nombre": "arrendatarios", "tipo": "integer", "valor": None},
            {"nombre": "matterport", "tipo": "input", "valor": "https://example.com/tour"},
        ),
        **FAKE_AGENT,
    }
    entity.update(entity_overrides)
    return {
        "entity": entity,
        "asesor": {"nombre": "Agente Ejemplo", "telefono": "70000001"},
        "oficina": {"nombre": "Oficina Ejemplo"},
        "fotos": [
            {"orden": 2, "large": "https://cdn.example/b.jpg", "asesor": "https://cdn.example/b-wm.jpg"},
            {"orden": 1, "large": "https://cdn.example/a.jpg"},
            {"orden": 3, "large": "https://cdn.example/c.jpg"},
            {"orden": 4, "large": "https://cdn.example/a.jpg"},  # repeated photo
            {"orden": 5},  # no image
        ],
        "planos": [{"path": "https://cdn.example/plano.jpg"}],
    }


def _parse(payload: dict) -> details.ListingDetail:
    return details.parse_detail(payload, property_id="132780", url=URL, fetched_at=FETCHED_AT)


class ParseDetailTests(unittest.TestCase):
    def test_property_fields_are_kept_and_typed(self):
        record = _parse(_payload())
        self.assertEqual(record.fetch_status, "ok")
        self.assertEqual(record.listing_status, "enPromocion")
        self.assertEqual(record.is_published, 1)
        self.assertEqual((record.property_subtype, record.operation), ("casa", "venta"))
        self.assertEqual((record.department, record.municipality), ("Oruro", "Sur"))
        self.assertEqual((record.street, record.street_number), ("Calle Ejemplo entre Av. Uno", "17"))
        self.assertAlmostEqual(record.latitude, -17.9741749)
        self.assertAlmostEqual(record.longitude, -67.1345234)
        self.assertEqual((record.land_m2, record.built_m2), (375.0, 276.5))
        self.assertEqual((record.bedrooms, record.bathrooms, record.half_bathrooms), (4, 1, None))
        self.assertEqual((record.rooms, record.parking_spaces, record.floors_built), (4, 6, 2))
        self.assertEqual(record.year_built, 2023)
        self.assertEqual((record.construction_quality, record.condition), ("Media Alta", "Muy Bueno"))
        self.assertEqual(record.maintenance_fee, 160.0)
        self.assertEqual((record.days_on_site, record.days_since_modified), (16, 16))
        self.assertEqual(record.modified_at, "2026-12-10 15:58:41.000000")
        self.assertIsNone(record.last_remodel_at)

    def test_no_personal_data_reaches_the_record(self):
        serialized = json.dumps(asdict(_parse(_payload())), ensure_ascii=False)
        for value in [*FAKE_AGENT.values(), "Agente Ejemplo", "Oficina Ejemplo"]:
            self.assertNotIn(value, serialized)
        self.assertNotIn("b-wm.jpg", serialized)  # watermarked agent variant
        self.assertNotIn("plano.jpg", serialized)  # floor plans are not photos

    def test_hidden_street_drops_street_and_number(self):
        record = _parse(_payload(ocultarCalleInternet=True))
        self.assertIsNone(record.street)
        self.assertIsNone(record.street_number)
        self.assertIsNotNone(record.latitude)

    def test_hidden_number_keeps_street(self):
        record = _parse(_payload(ocultarNumeroInternet="1"))
        self.assertEqual(record.street, "Calle Ejemplo entre Av. Uno")
        self.assertIsNone(record.street_number)

    def test_hidden_map_drops_coordinates(self):
        for flag in (1, "1", True):
            record = _parse(_payload(ocultarMapaInternet=flag))
            self.assertIsNone(record.latitude)
            self.assertIsNone(record.longitude)

    def test_missing_zero_or_invalid_coordinates_are_null(self):
        self.assertIsNone(_parse(_payload(lat="0", lon="0")).latitude)
        self.assertIsNone(_parse(_payload(lat="", lon=None)).longitude)
        self.assertIsNone(_parse(_payload(lat="-95.5")).latitude)
        self.assertIsNone(_parse(_payload(lon="abc")).longitude)

    def test_photos_in_display_order_without_repeats(self):
        record = _parse(_payload())
        self.assertEqual(
            json.loads(record.photo_urls),
            ["https://cdn.example/a.jpg", "https://cdn.example/b.jpg", "https://cdn.example/c.jpg"],
        )
        self.assertEqual(record.photo_count, 3)

    def test_no_photos(self):
        payload = _payload()
        payload["fotos"] = []
        record = _parse(payload)
        self.assertEqual((record.photo_count, record.photo_urls), (0, "[]"))

    def test_checklist_keeps_only_filled_in_items(self):
        features = json.loads(_parse(_payload()).features_json)
        self.assertEqual(features, {"albercaPrivada": True, "anioConstruccion": 2018, "tipoOrientacion": "sur"})

    def test_checklist_present_but_empty_vs_missing(self):
        unticked = _campos({"nombre": "sauna", "tipo": "checkbox", "valor": False})
        self.assertEqual(_parse(_payload(caracteristicasJSON=unticked)).features_json, "{}")
        self.assertIsNone(_parse(_payload(caracteristicasJSON=_campos())).features_json)
        self.assertIsNone(_parse(_payload(caracteristicasJSON=None)).features_json)
        self.assertIsNone(_parse(_payload(caracteristicasJSON="not json")).features_json)


class FetchTests(unittest.TestCase):
    def test_json_url_replaces_the_query(self):
        self.assertEqual(details.detail_json_url(URL + "?ref=x"), URL + "?json=true")
        with self.assertRaises(ValueError):
            details.detail_json_url("https://example.com/propiedad/1_x")

    def test_404_becomes_not_found_record(self):
        error = HTTPError(URL, 404, "Not Found", {}, None)
        with mock.patch.object(details, "urlopen", side_effect=error):
            record = details.fetch_detail("132780", URL)
        self.assertEqual(record.fetch_status, "not_found")
        self.assertEqual((record.property_id, record.url), ("132780", URL))
        self.assertIsNone(record.photo_urls)
        self.assertIsNone(record.listing_status)

    def test_other_errors_raise_after_retries(self):
        error = HTTPError(URL, 503, "Unavailable", {}, None)
        with mock.patch.object(details, "urlopen", side_effect=error) as urlopen, mock.patch.object(details.time, "sleep"):
            with self.assertRaises(RuntimeError):
                details.fetch_detail("132780", URL)
        self.assertEqual(urlopen.call_count, details.DEFAULT_REQUEST_RETRIES)

    def test_parquet_types(self):
        records = [
            _parse(_payload()),
            details.not_found_detail(property_id="1", url=URL, fetched_at=FETCHED_AT),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "details.parquet"
            detail_runner.write_parquet(records, path)
            table = pq.read_table(path)
        schema = {field.name: str(field.type) for field in table.schema}
        self.assertEqual(schema["insert_datetime"], "timestamp[us, tz=UTC]")
        self.assertEqual(schema["latitude"], "double")
        self.assertEqual(schema["bedrooms"], "int64")
        self.assertEqual(schema["photo_urls"], "string")
        self.assertEqual(table.num_rows, 2)


class RunnerTests(unittest.TestCase):
    def test_property_id_from_url(self):
        self.assertEqual(runner.property_id_from_url(URL), "132780")
        with self.assertRaises(ValueError):
            runner.property_id_from_url("https://c21.com.bo/v/resultados")

    def test_explicit_urls_give_one_entry_per_listing(self):
        todo = detail_runner.todo_from_urls(
            runner.SOURCE, [URL, URL + "-nuevo-slug", "https://c21.com.bo/propiedad/1_x"]
        )
        self.assertEqual(todo, [("132780", URL), ("1", "https://c21.com.bo/propiedad/1_x")])

    def test_todo_query_skips_listings_already_fetched(self):
        sql = " ".join(runner.SOURCE.todo_sql().split()).lower()
        self.assertIn("from bolivia_real_estate.bronze.raw_c21_listings as listings", sql)
        self.assertIn("not exists", sql)
        self.assertIn("raw_c21_listing_details", sql)
        self.assertIn("group by listings.property_id", sql)

    def test_recheck_query_takes_gone_listings_without_a_final_status(self):
        sql = " ".join(runner.SOURCE.recheck_sql().split())
        self.assertIn("listings.last_batch_id < latest_scrape.batch_id", sql)  # gone from the latest scrape
        self.assertIn("last_check.checked_at < latest_scrape.started_at", sql)  # at most once per scrape
        self.assertIn("last_check.fetch_status = 'ok'", sql)  # a deleted page is not asked for again
        self.assertIn("not in ('cerrada', 'expirada', 'cancelada')", sql)

    def test_recheck_flag_selects_the_recheck_query(self):
        for flags, expected in (([], runner.SOURCE.todo_sql()), (["--recheck-gone"], runner.SOURCE.recheck_sql())):
            args = detail_runner.build_parser(runner.SOURCE).parse_args(flags)
            connection = mock.MagicMock()
            cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
            cursor.fetchall.return_value = [(132780, URL)]
            with mock.patch.object(detail_runner, "_connect", return_value=connection):
                self.assertEqual(detail_runner.todo_from_snowflake(runner.SOURCE, args), [("132780", URL)])
            cursor.execute.assert_called_once_with(expected)

    def test_recheck_cannot_be_combined_with_explicit_urls(self):
        parser = detail_runner.build_parser(runner.SOURCE)
        args = parser.parse_args(["--recheck-gone", "--listing-url", URL, "--no-upload", "--output", "x"])
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            detail_runner.preflight(parser, args)

    def test_recheck_is_only_offered_by_sources_with_final_statuses(self):
        source = replace(runner.SOURCE, final_statuses=())
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            detail_runner.build_parser(source).parse_args(["--recheck-gone"])
        with self.assertRaises(ValueError):
            source.recheck_sql()

    def test_copy_statement_comes_from_the_load_script(self):
        sql = runner.SOURCE.copy_sql()
        self.assertTrue(sql.startswith("COPY INTO BOLIVIA_REAL_ESTATE.BRONZE.RAW_C21_LISTING_DETAILS ("))
        self.assertIn("/c21_details/", sql)
        self.assertNotIn("RAW_C21_LISTINGS (", sql)

    def test_lock_refuses_a_second_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "run.lock"
            with detail_runner.run_lock(runner.SOURCE, lock):
                with self.assertRaises(SystemExit):
                    with detail_runner.run_lock(runner.SOURCE, lock):
                        pass
            self.assertFalse(lock.exists())

    def test_fetch_all_skips_failures_and_counts(self):
        ok = _parse(_payload())
        gone = details.not_found_detail(property_id="2", url=URL, fetched_at=FETCHED_AT)
        outcomes = {"1": ok, "2": gone, "3": RuntimeError("timeout")}

        def fake_fetch(property_id, url):
            outcome = outcomes[property_id]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        writer = mock.Mock()
        stats = detail_runner.RunStats()
        todo = [("1", URL), ("2", URL), ("3", URL)]
        with mock.patch.object(runner, "fetch_detail", side_effect=fake_fetch), mock.patch.object(runner, "polite_pause"):
            detail_runner.fetch_all(runner.SOURCE, todo, writer, max_consecutive_errors=5, stats=stats)
        self.assertEqual((stats.ok, stats.not_found, stats.errors, stats.stopped_early), (1, 1, 1, False))
        self.assertEqual(writer.add.call_count, 2)  # the failed listing is not recorded, so it is retried

    def test_fetch_all_stops_after_consecutive_errors(self):
        stats = detail_runner.RunStats()
        todo = [(str(i), URL) for i in range(10)]
        with mock.patch.object(runner, "fetch_detail", side_effect=RuntimeError("down")), mock.patch.object(
            runner, "polite_pause"
        ):
            detail_runner.fetch_all(runner.SOURCE, todo, mock.Mock(), max_consecutive_errors=3, stats=stats)
        self.assertEqual((stats.errors, stats.stopped_early), (3, True))


if __name__ == "__main__":
    unittest.main()
