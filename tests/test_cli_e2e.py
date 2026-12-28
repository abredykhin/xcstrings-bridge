"""End-to-end subprocess tests for the `python3 -m xcstrings_bridge` CLI."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLE_CATALOG = REPO_ROOT / "examples" / "Localizable.xcstrings"


def _run_cli(args: list[str], *, stdin_text: str | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "xcstrings_bridge", *args],
        input=stdin_text,
        capture_output=True,
        text=True,
        env=env,
    )


class CliEndToEndTests(unittest.TestCase):
    def test_version_and_clean_filter(self):
        ver = _run_cli(["--version"])
        self.assertEqual(ver.returncode, 0)
        self.assertIn("0.1.0", ver.stdout)

        cleaned = _run_cli(["clean"], stdin_text='{"b": 1, "a": 2}')
        self.assertEqual(cleaned.returncode, 0)
        self.assertEqual(cleaned.stdout, '{\n  "a": 2,\n  "b": 1\n}\n')

    def test_example_catalog_is_canonical_and_passes_strict_check(self):
        fmt = _run_cli(["format", "--check", str(EXAMPLE_CATALOG)])
        self.assertEqual(fmt.returncode, 0, fmt.stderr)

        chk = _run_cli(["check", "--strict", "--catalog", str(EXAMPLE_CATALOG)])
        self.assertEqual(chk.returncode, 0, chk.stderr)
        self.assertIn("passed checks", chk.stdout)

    def test_compile_check_report_name_and_names_for_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            out_dir = root / "res"

            comp = _run_cli(["compile", "--catalog", str(EXAMPLE_CATALOG), "--out", str(out_dir)])
            self.assertEqual(comp.returncode, 0, comp.stderr)
            self.assertIn("compiled 6 locales", comp.stdout)

            chk = _run_cli(
                ["check", "--strict", "--catalog", str(EXAMPLE_CATALOG), "--out", str(out_dir)]
            )
            self.assertEqual(chk.returncode, 0, chk.stderr)

            rep = _run_cli(["report", "--catalog", str(EXAMPLE_CATALOG), "--json"])
            self.assertEqual(rep.returncode, 0, rep.stderr)
            report_data = json.loads(rep.stdout)
            self.assertEqual(report_data["source_language"], "en")
            self.assertEqual(len(report_data["locales"]), 6)

            nm = _run_cli(["name", "%@ shared %lld items", "--catalog", str(EXAMPLE_CATALOG)])
            self.assertEqual(nm.returncode, 0, nm.stderr)
            self.assertIn("R.plurals.shared_items_abdf8c", nm.stdout)
            self.assertIn("(quantity)", nm.stdout)

            swift = root / "ShareView.swift"
            swift.write_text(
                'import SwiftUI\n'
                'struct ShareView: View {\n'
                '    var body: some View {\n'
                '        Text("Sync complete")\n'
                '        Text("\\(user) shared \\(count) items")\n'
                '    }\n'
                '}\n',
                encoding="utf-8",
            )
            nf = _run_cli(["names-for", str(swift), "--catalog", str(EXAMPLE_CATALOG)])
            self.assertEqual(nf.returncode, 0, nf.stderr)
            self.assertIn("R.plurals.shared_items_abdf8c", nf.stdout)
            self.assertIn("2 matched, 0 unmatched.", nf.stdout)


if __name__ == "__main__":
    unittest.main()
