"""Tests for deterministic Android resource naming and Swift literal scanning."""

import contextlib
import io
import json
import pathlib
import tempfile
import unittest

from xcstrings_bridge.cli import main
from xcstrings_bridge.naming import (
    format_swift_literal,
    normalize_key,
    resource_name,
    scan_swift_files,
    swift_literals,
)


class NamingTests(unittest.TestCase):
    def test_resource_name_determinism_and_sanitization(self):
        n1 = resource_name("Save changes")
        n2 = resource_name("Save changes")
        self.assertEqual(n1, n2)
        self.assertTrue(n1.startswith("save_changes_"))
        self.assertEqual(len(n1.rsplit("_", 1)[1]), 6)

        # Strips format specifiers and apostrophes.
        self.assertTrue(resource_name("Don't delete %lld items").startswith("dont_delete_items_"))

        # Splits camelCase and handles Unicode diacritics.
        self.assertTrue(resource_name("syncNow Café").startswith("sync_now_cafe_"))

        # Leading digits get n_ prefix; non-ASCII-only keys get s_ prefix.
        self.assertTrue(resource_name("24 hours left").startswith("n_24_hours_left_"))
        self.assertTrue(resource_name("日本語").startswith("s_"))

        # Long keys truncate cleanly within slug limit + hash suffix.
        long_key = " ".join(["notification"] * 10)
        long_name = resource_name(long_key)
        slug, digest = long_name.rsplit("_", 1)
        self.assertLessEqual(len(slug), 40)
        self.assertEqual(len(digest), 6)

        # Near-identical keys never collide.
        self.assertNotEqual(resource_name("Save"), resource_name("Save!"))

    def test_normalize_key_for_interpolated_matching(self):
        self.assertEqual(normalize_key("Synced %lld of %lld files"), "Synced \x00 of \x00 files")
        self.assertEqual(normalize_key("Progress: %lld%%"), "Progress: \x00%")

    def test_swift_literals_comments_raw_multiline_and_interpolation(self):
        src = '''
        import SwiftUI
        // Text("ignored line comment")
        /* outer /* nested Text("ignored nested comment") */ still comment */
        struct DemoView: View {
            var body: some View {
                VStack {
                    Text("Hello world")
                    Text("Synced \\(count) files")
                    Text(verbatim: "Raw token")
                    Button("Save", action: {})
                    Label(title: "Settings", systemImage: "gear")
                    let msg = String(localized: #"Path C:\\temp"#)
                    Text("""
                        Line one
                        Line two
                        """)
                }
                .navigationTitle("Workspace")
            }
        }
        '''
        found = list(swift_literals(src))
        literals = [(item.context, item.literal) for item in found]
        self.assertIn(("Text", "Hello world"), literals)
        self.assertIn(("Text", "Synced \x00 files"), literals)
        self.assertIn(("Text(verbatim:)", "Raw token"), literals)
        self.assertIn(("Button", "Save"), literals)
        self.assertIn(("Label(title:)", "Settings"), literals)
        self.assertIn(("Label(systemImage:)", "gear"), literals)
        self.assertIn(("String(localized:)", "Path C:\\temp"), literals)
        self.assertIn(("Text", "Line one\nLine two"), literals)
        self.assertIn(("navigationTitle", "Workspace"), literals)
        # Commented-out literals must not appear.
        all_texts = [lit for _, lit in literals]
        self.assertNotIn("ignored line comment", all_texts)
        self.assertNotIn("ignored nested comment", all_texts)

    def test_scan_swift_files_with_and_without_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            swift_path = pathlib.Path(tmp) / "DemoView.swift"
            swift_path.write_text(
                'Text("Hello world")\n'
                'Text("Synced \\(n) files")\n'
                'Text(verbatim: "Do not localize")\n'
                'Text("Missing from catalog")\n'
                'Image(systemName: "star")\n',
                encoding="utf-8",
            )
            # Without catalog: returns localizing calls only (skips verbatim and systemName).
            matches, unmatched = scan_swift_files([swift_path])
            self.assertEqual(len(matches), 3)
            self.assertEqual(unmatched, [])

            # With catalog: matches exact + interpolated key and flags missing localizing string.
            matches, unmatched = scan_swift_files(
                [swift_path],
                catalog_keys=["Hello world", "Synced %lld files"],
            )
            self.assertEqual([m.keys for m in matches], [("Hello world",), ("Synced %lld files",)])
            self.assertEqual([u.literal for u in unmatched], ["Missing from catalog"])

    def test_cli_name_and_names_for(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["name", "Synced %lld files"])
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().strip(), resource_name("Synced %lld files"))

        with tempfile.TemporaryDirectory() as tmp:
            swift_path = pathlib.Path(tmp) / "Screen.swift"
            swift_path.write_text('Text("Synced \\(n) files")\n', encoding="utf-8")
            cat_path = pathlib.Path(tmp) / "Localizable.xcstrings"
            cat_path.write_text(
                json.dumps({"sourceLanguage": "en", "strings": {"Synced %lld files": {}}}),
                encoding="utf-8",
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = main(["names-for", str(swift_path), "--catalog", str(cat_path)])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn(resource_name("Synced %lld files"), out)
            self.assertIn("1 matched, 0 unmatched.", out)

    def test_format_swift_literal(self):
        self.assertEqual(format_swift_literal("Hello \x00\nDone"), '"Hello \\(...)\\nDone"')


if __name__ == "__main__":
    unittest.main()
