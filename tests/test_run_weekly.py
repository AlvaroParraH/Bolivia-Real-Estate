"""Weekly run: step order, resuming, stopping at the first failure and the checks before it (nothing real is run)."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "orchestration"))

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipelines" / "ingestion" / "bronze"))

import run_weekly as weekly  # noqa: E402

STEPS = weekly.build_steps("snow", "test-connection")
NAMES = [step.name for step in STEPS]


def _python(code: str, success_pattern: str | None = None, name: str = "step") -> weekly.Step:
    return weekly.Step(name, name, (sys.executable, "-c", code), success_pattern)


class StepTests(unittest.TestCase):
    def test_bronze_is_loaded_after_every_scrape_and_before_details_recheck_and_dbt(self):
        load = NAMES.index("load_bronze")
        self.assertEqual(set(NAMES[:load]), {"scrape_c21", "scrape_remax", "scrape_firmacasas", "scrape_alfa"})
        self.assertEqual(NAMES[-2:], ["recheck_c21", "dbt_build"])
        self.assertEqual(len([name for name in NAMES[load:] if name.startswith("details_")]), 4)

    def test_every_script_exists(self):
        for step in STEPS:
            for part in step.command[1:]:
                if part.endswith((".py", ".sql")):
                    self.assertTrue(Path(part).is_file(), part)

    def test_connection_reaches_every_snowflake_step(self):
        for step in STEPS[4:]:
            self.assertIn("test-connection", step.command, step.name)

    def test_from_and_skip(self):
        chosen = weekly.select_steps(STEPS, "details_alfa", ["recheck_c21"])
        self.assertEqual([step.name for step in chosen], ["details_alfa", "dbt_build"])


class RunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)
        patcher = mock.patch.object(weekly, "LOGS", self.logs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, steps, skip=()):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = weekly._run(steps, skip)
        return code, output.getvalue()

    def test_stops_at_the_first_failure_and_says_how_to_continue(self):
        marker = self.logs / "ran"
        steps = [
            _python("print('one')", name="first"),
            _python("print('bad'); raise SystemExit(3)", name="second"),
            _python(f"open({str(marker)!r}, 'w')", name="third"),
        ]
        code, output = self._run(steps, skip=["other"])
        self.assertEqual(code, 1)
        self.assertFalse(marker.exists())
        self.assertIn("Not run: third", output)
        self.assertIn("--from second --skip other", output)

    def test_success_keeps_the_output_in_the_log(self):
        code, _ = self._run([_python("print('hello from the step')")])
        self.assertEqual(code, 0)
        log = next(self.logs.glob("weekly_run_*.log")).read_text()
        self.assertIn("hello from the step", log)

    def test_exit_code_0_without_the_success_text_is_a_failure(self):
        self.assertEqual(self._run([_python("print('3 errors')", "successfully")])[0], 1)
        self.assertEqual(self._run([_python("print('done successfully')", "successfully")])[0], 0)


    def test_dbt_warnings_pass_but_errors_do_not(self):
        pattern = STEPS[-1].success_pattern
        for summary, expected in (
            ("Finished 'build' successfully for target 'dev' [21.7s]", 0),
            ("Finished 'build' with 1 warning for target 'dev' [2m 26s]", 0),
            ("Finished 'build' with 2 errors for target 'dev' [1m]", 1),
            ("Finished 'build' with 1 warning and 2 errors for target 'dev' [1m]", 1),
        ):
            with self.subTest(summary):
                self.assertEqual(self._run([_python(f"print({summary!r})", pattern)])[0], expected)


class StartTests(unittest.TestCase):
    def test_dry_run_runs_nothing(self):
        with mock.patch.object(weekly.subprocess, "run") as run, mock.patch.object(
            weekly.subprocess, "Popen"
        ) as popen, contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(weekly.main(["--dry-run"]), 0)
        run.assert_not_called()
        popen.assert_not_called()
        for name in NAMES:
            self.assertIn(name, output.getvalue())

    def test_failed_sign_in_stops_before_scraping(self):
        failed = mock.Mock(returncode=1, stdout="", stderr="login failed")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            weekly, "run_lock", lambda: contextlib.nullcontext()
        ), mock.patch.object(weekly, "LOGS", Path(tmp)), mock.patch.object(
            weekly, "find_snow", return_value="snow"
        ), mock.patch("azure_blob_uploader.check_azure_settings"), mock.patch.object(
            weekly.subprocess, "run", return_value=failed
        ), mock.patch.object(weekly, "run_step") as run_step, contextlib.redirect_stdout(
            io.StringIO()
        ), contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(weekly.main([]), 1)
        run_step.assert_not_called()
        self.assertIn("login failed", errors.getvalue())

    def test_second_run_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "weekly.lock"
            with weekly.run_lock(lock):
                with self.assertRaises(SystemExit):
                    with weekly.run_lock(lock):
                        pass
            with weekly.run_lock(lock):  # free again afterwards
                pass


if __name__ == "__main__":
    unittest.main()
