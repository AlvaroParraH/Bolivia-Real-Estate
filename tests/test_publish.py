"""Upload is gated on the +/-5% completeness check; no files are kept locally (no network)."""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import publish  # noqa: E402
from completeness import build_record  # noqa: E402

AZURE_ENV_NAMES = (
    "AZURE_STORAGE_CONNECTION_STRING",
    "AZURE_STORAGE_CONTAINER_SAS_URL",
    "AZURE_STORAGE_ACCOUNT_URL",
    "AZURE_STORAGE_SAS_TOKEN",
    "AZURE_STORAGE_CONTAINER",
)


@dataclass
class _Listing:
    insert_datetime: str
    city: str
    property_id: str
    price_amount: float | None


def _listings(city: str, count: int) -> list[_Listing]:
    return [_Listing("2026-12-14T10:00:00+00:00", city, f"{city}-{i}", 1000.0 + i) for i in range(count)]


def _record(expected: int, scraped: int) -> dict:
    return build_record(
        url="https://example.com/search",
        city="all",
        heading=f"{expected} results",
        expected=expected,
        scraped=scraped,
        pages=1,
        tolerance=0.05,
        limited=False,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    publish.add_publish_arguments(parser)
    return parser


class PublishBatchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.log_file = self.root / "logs" / "processed_files.log"
        self.uploaded_dirs: list[Path] = []

        def fake_upload(*, file_paths, container_name, prefix):
            self.uploaded_dirs.append(file_paths[0].parent)
            for path in file_paths:
                self.assertTrue(path.exists(), "files must exist while uploading")
            return [f"https://acct.blob.core.windows.net/{container_name}/{prefix}/{p.name}?sv=x&sig=SECRET" for p in file_paths]

        patcher = mock.patch.object(publish, "upload_files_to_azure_blob", side_effect=fake_upload)
        self.upload = patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self._tmp.cleanup()

    def _publish(self, completeness, buckets=None, argv=()):
        args = _parser().parse_args(["--azure-container", "listings", *argv])
        buckets = buckets if buckets is not None else {"la-paz": _listings("la-paz", 60), "oruro": _listings("oruro", 40)}
        with contextlib.redirect_stdout(io.StringIO()):
            return publish.publish_batch(
                source="test",
                label="Test",
                city_buckets=buckets,
                completeness=completeness,
                args=args,
                timestamp="20261214_100000",
                export_json=lambda rows, path: Path(path).write_text("[]"),
                log_file=self.log_file,
            )

    def test_check_passes_uploads_and_keeps_nothing_locally(self):
        urls = self._publish([_record(expected=100, scraped=100)])
        self.upload.assert_called_once()
        kwargs = self.upload.call_args.kwargs
        self.assertEqual(kwargs["prefix"], "test/20261214_100000")
        self.assertEqual(sorted(p.name for p in kwargs["file_paths"]), [
            "test_house_listings_la-paz_20261214_100000.parquet",
            "test_house_listings_oruro_20261214_100000.parquet",
        ])
        self.assertFalse(self.uploaded_dirs[0].exists(), "temporary folder must be deleted after upload")
        self.assertTrue(all("?" not in url for url in urls), "SAS token must be stripped")
        self.assertNotIn("SECRET", self.log_file.read_text())

    def test_within_five_percent_still_uploads(self):
        self._publish([_record(expected=100, scraped=95)])
        self.upload.assert_called_once()

    def test_check_fails_uploads_nothing(self):
        with self.assertRaises(SystemExit) as raised:
            self._publish([_record(expected=100, scraped=94)])
        self.assertIn("nothing uploaded", str(raised.exception))
        self.upload.assert_not_called()
        self.assertIn("blob_upload_skipped", self.log_file.read_text())

    def test_too_many_rows_also_fails(self):
        with self.assertRaises(SystemExit):
            self._publish([_record(expected=100, scraped=106)])
        self.upload.assert_not_called()

    def test_allow_incomplete_uploads_anyway(self):
        self._publish([_record(expected=100, scraped=50)], argv=["--allow-incomplete"])
        self.upload.assert_called_once()

    def test_no_listings_fails_without_upload(self):
        with self.assertRaises(SystemExit):
            self._publish([_record(expected=100, scraped=0)], buckets={})
        self.upload.assert_not_called()

    def test_no_upload_keeps_files_in_output(self):
        out = self.root / "out"
        self._publish([_record(expected=100, scraped=100)], argv=["--no-upload", "--output", str(out)])
        self.upload.assert_not_called()
        self.assertEqual(len(list((out / "20261214_100000").glob("*.parquet"))), 2)


class PreflightTests(unittest.TestCase):
    def _preflight(self, argv, env):
        parser = _parser()
        args = parser.parse_args(argv)
        with mock.patch.dict(os.environ, env, clear=False):
            for name in AZURE_ENV_NAMES:
                if name not in env:
                    os.environ.pop(name, None)
            with contextlib.redirect_stderr(io.StringIO()):
                publish.preflight(parser, args)

    def test_missing_credentials_fail_before_scraping(self):
        with self.assertRaises(SystemExit):
            self._preflight([], {})

    def test_missing_container_fails(self):
        with self.assertRaises(SystemExit):
            self._preflight([], {"AZURE_STORAGE_CONNECTION_STRING": "x"})

    def test_connection_string_and_container_pass(self):
        self._preflight([], {"AZURE_STORAGE_CONNECTION_STRING": "x", "AZURE_STORAGE_CONTAINER": "listings"})

    def test_container_sas_url_needs_no_container_name(self):
        self._preflight([], {"AZURE_STORAGE_CONTAINER_SAS_URL": "https://a.blob.core.windows.net/c?sig=x"})

    def _preflight_runner(self, argv, env):
        parser = _parser()
        parser.add_argument("--limit", type=int, default=None)
        args = parser.parse_args(argv)
        with mock.patch.dict(os.environ, env, clear=False), contextlib.redirect_stderr(io.StringIO()):
            publish.preflight(parser, args)

    def test_limit_run_cannot_upload(self):
        env = {"AZURE_STORAGE_CONNECTION_STRING": "x", "AZURE_STORAGE_CONTAINER": "listings"}
        with self.assertRaises(SystemExit):
            self._preflight_runner(["--limit", "5"], env)
        self._preflight_runner(["--limit", "5", "--no-upload", "--output", "/tmp/x"], env)

    def test_no_upload_requires_output(self):
        with self.assertRaises(SystemExit):
            self._preflight(["--no-upload"], {})
        self._preflight(["--no-upload", "--output", "/tmp/x"], {})


if __name__ == "__main__":
    unittest.main()
