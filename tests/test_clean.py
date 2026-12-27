"""Tests for canonical JSON cleaning, formatting, and git filter installation."""

import io
import json
import pathlib
import subprocess
import tempfile
import unittest

from xcstrings_bridge.clean import (
    GITATTRIBUTES_LINE,
    canonicalize_json,
    clean_stream,
    format_files,
    install_filter,
)
from xcstrings_bridge.cli import main


class CleanTests(unittest.TestCase):
    def test_canonicalize_sorts_keys_preserves_unicode_and_adds_newline(self):
        raw = '{"version":"1.0","strings":{"z":{"localizations":{"uk":{"stringUnit":{"value":"Привіт"}}}},"a":{}},"sourceLanguage":"en"}'
        out = canonicalize_json(raw)
        self.assertTrue(out.endswith("\n"))
        self.assertIn('"Привіт"', out)
        self.assertNotIn("\\u041f", out)
        # Keys sorted alphabetically at every nesting depth.
        self.assertLess(out.index('"sourceLanguage"'), out.index('"strings"'))
        self.assertLess(out.index('"strings"'), out.index('"version"'))
        self.assertLess(out.index('"a"'), out.index('"z"'))
        # Idempotent on second pass.
        self.assertEqual(out, canonicalize_json(out))

    def test_canonicalize_rejects_invalid_json(self):
        with self.assertRaises(json.JSONDecodeError):
            canonicalize_json("{not valid json")

    def test_clean_stream_roundtrip(self):
        src = io.StringIO('{"b": 1, "a": 2}')
        dst = io.StringIO()
        clean_stream(src, dst)
        self.assertEqual(dst.getvalue(), '{\n  "a": 2,\n  "b": 1\n}\n')

    def test_format_files_check_and_inplace(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "Localizable.xcstrings"
            p.write_text('{"b":1,"a":2}', encoding="utf-8")

            # --check reports file without editing it.
            changed = format_files([p], check=True)
            self.assertEqual(changed, [p])
            self.assertEqual(p.read_text(encoding="utf-8"), '{"b":1,"a":2}')

            # Format in place.
            changed = format_files([p], check=False)
            self.assertEqual(changed, [p])
            self.assertEqual(p.read_text(encoding="utf-8"), '{\n  "a": 2,\n  "b": 1\n}\n')

            # Second pass is a no-op.
            self.assertEqual(format_files([p], check=True), [])

    def test_cli_format_check_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "Localizable.xcstrings"
            p.write_text('{"b":1,"a":2}', encoding="utf-8")
            self.assertEqual(main(["format", "--check", str(p)]), 1)
            self.assertEqual(main(["format", str(p)]), 0)
            self.assertEqual(main(["format", "--check", str(p)]), 0)

    def test_install_filter_dry_run_and_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)

            dry = install_filter(repo, apply=False)
            self.assertFalse(dry.applied)
            self.assertFalse((repo / ".gitattributes").exists())

            applied = install_filter(repo, apply=True)
            self.assertTrue(applied.applied)
            self.assertTrue(applied.gitattributes_updated)
            attrs = (repo / ".gitattributes").read_text(encoding="utf-8")
            self.assertIn(GITATTRIBUTES_LINE, attrs)

            # Re-applying is idempotent and does not duplicate the .gitattributes line.
            again = install_filter(repo, apply=True)
            self.assertFalse(again.gitattributes_updated)
            attrs_after = (repo / ".gitattributes").read_text(encoding="utf-8")
            self.assertEqual(attrs_after.count(GITATTRIBUTES_LINE), 1)

            clean_cfg = subprocess.run(
                ["git", "-C", str(repo), "config", "--local", "--get", "filter.xcstrings.clean"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            self.assertEqual(clean_cfg, "xcstrings-bridge clean")


if __name__ == "__main__":
    unittest.main()
