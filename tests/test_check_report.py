"""Tests for CI drift checking, strict parity linting, Android ref verification, and reports."""

import contextlib
import io
import json
import pathlib
import tempfile
import unittest

from xcstrings_bridge.cli import main
from xcstrings_bridge.compiler import (
    Catalog,
    DEFAULT_OUT_FILENAME,
    build_report,
    check_android_references,
    check_drift,
    format_report,
)
from xcstrings_bridge.naming import resource_name

EXAMPLE_CATALOG = pathlib.Path(__file__).resolve().parent.parent / "examples" / "Localizable.xcstrings"


class CheckAndReportTests(unittest.TestCase):
    def test_drift_detection_clean_modified_missing_and_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = pathlib.Path(tmp) / "res"
            self.assertEqual(main(["compile", "--catalog", str(EXAMPLE_CATALOG), "--out", str(out_dir)]), 0)
            self.assertEqual(main(["check", "--catalog", str(EXAMPLE_CATALOG), "--out", str(out_dir)]), 0)
            self.assertEqual(
                main(["compile", "--check", "--catalog", str(EXAMPLE_CATALOG), "--out", str(out_dir)]),
                0,
            )

            # Modify one generated file -> drift detected.
            de_file = out_dir / "values-de" / DEFAULT_OUT_FILENAME
            original = de_file.read_text(encoding="utf-8")
            de_file.write_text(original + "<!-- manual edit -->\n", encoding="utf-8")
            self.assertEqual(main(["check", "--catalog", str(EXAMPLE_CATALOG), "--out", str(out_dir)]), 1)
            de_file.write_text(original, encoding="utf-8")

            # Remove one generated file -> missing file detected.
            uk_file = out_dir / "values-uk" / DEFAULT_OUT_FILENAME
            uk_backup = uk_file.read_text(encoding="utf-8")
            uk_file.unlink()
            cat = Catalog(EXAMPLE_CATALOG)
            problems = check_drift(cat, out_dir)
            self.assertTrue(any("missing generated file" in p for p in problems))
            uk_file.write_text(uk_backup, encoding="utf-8")

            # Add an unconfigured stale locale directory -> stale file detected.
            stale_dir = out_dir / "values-fr"
            stale_dir.mkdir()
            (stale_dir / DEFAULT_OUT_FILENAME).write_text("<resources/>\n", encoding="utf-8")
            problems = check_drift(cat, out_dir)
            self.assertTrue(any("stale generated file" in p for p in problems))

    def test_strict_mode_fails_on_translation_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "Localizable.xcstrings"
            p.write_text(
                json.dumps(
                    {
                        "sourceLanguage": "en",
                        "strings": {
                            "Hello %@": {
                                "localizations": {
                                    "en": {"stringUnit": {"value": "Hello %@"}},
                                    "de": {"stringUnit": {"value": "Hallo %lld"}},
                                }
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            # Non-strict drops German with a warning, exit 0.
            self.assertEqual(main(["check", "--catalog", str(p)]), 0)
            # Strict fails because German translation was dropped.
            self.assertEqual(main(["check", "--strict", "--catalog", str(p)]), 1)

    def test_check_android_references_detects_missing_and_kind_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            kt_dir = root / "app" / "src" / "main" / "java" / "com" / "example"
            kt_dir.mkdir(parents=True)

            valid_str = resource_name("Sync complete")
            valid_pl = resource_name("%lld pending tasks")

            kt_file = kt_dir / "Screen.kt"
            kt_file.write_text(
                f"val a = getString(R.string.{valid_str})\n"
                f"val b = getQuantityString(R.plurals.{valid_pl}, n, n)\n"
                f"val wrongKind = getString(R.string.{valid_pl})\n"
                f"val missing = getString(R.string.does_not_exist_123456)\n",
                encoding="utf-8",
            )

            cat = Catalog(EXAMPLE_CATALOG)
            problems = check_android_references(cat, root / "app")
            self.assertEqual(len(problems), 2)
            self.assertTrue(any(f"R.plurals.{valid_pl}" in p for p in problems))
            self.assertTrue(any("does_not_exist_123456" in p for p in problems))

            # Clean file passes via CLI.
            kt_file.write_text(
                f"val a = getString(R.string.{valid_str})\n"
                f"val b = getQuantityString(R.plurals.{valid_pl}, n, n)\n",
                encoding="utf-8",
            )
            self.assertEqual(
                main(["check", "--catalog", str(EXAMPLE_CATALOG), "--android-src", str(root / "app")]),
                0,
            )

    def test_report_table_and_json_output(self):
        cat = Catalog(EXAMPLE_CATALOG)
        rows = {r.locale: r for r in build_report(cat)}
        self.assertEqual(rows["en"].missing, 0)
        self.assertEqual(rows["en"].coverage_pct, 100.0)
        # Arabic translates 2 of 5 translatable keys in the sample catalog.
        self.assertEqual(rows["ar"].missing, 3)
        self.assertEqual(rows["ar"].coverage_pct, 40.0)
        self.assertEqual(rows["zh-Hans"].android_dir, "values-b+zh+Hans")

        table = format_report(cat)
        self.assertIn("values-es-rMX", table)
        self.assertIn("values-b+zh+Hans", table)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["report", "--catalog", str(EXAMPLE_CATALOG), "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["source_language"], "en")
        self.assertEqual(len(payload["locales"]), 6)


if __name__ == "__main__":
    unittest.main()
