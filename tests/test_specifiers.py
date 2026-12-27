"""Tests for iOS format specifier parsing, validation, Android rewriting, and XML escaping."""

import unittest

from xcstrings_bridge import CatalogError
from xcstrings_bridge.specifiers import (
    ArgToken,
    PercentToken,
    SubToken,
    TextToken,
    escape_android_xml,
    extract_signature,
    has_args,
    has_stray_percent,
    number_args,
    to_android_format,
    tokenize,
)


class SpecifierTests(unittest.TestCase):
    def test_tokenize_basic_and_positional_specifiers(self):
        tokens = tokenize("Downloaded %1$lld of %2$lld files (%3$.1f%%) for %4$@")
        self.assertEqual(
            tokens,
            [
                TextToken("Downloaded "),
                ArgToken(pos=1, kind="d", format_spec=""),
                TextToken(" of "),
                ArgToken(pos=2, kind="d", format_spec=""),
                TextToken(" files ("),
                ArgToken(pos=3, kind="f", format_spec=".1"),
                PercentToken(),
                TextToken(") for "),
                ArgToken(pos=4, kind="s", format_spec=""),
            ],
        )
        self.assertTrue(has_args(tokens))
        self.assertFalse(has_stray_percent(tokens))

    def test_tokenize_width_length_and_substitution(self):
        tokens = tokenize("%02d:%02d (%lf) %#@items@")
        self.assertEqual(
            tokens,
            [
                ArgToken(pos=None, kind="d", format_spec="02"),
                TextToken(":"),
                ArgToken(pos=None, kind="d", format_spec="02"),
                TextToken(" ("),
                ArgToken(pos=None, kind="f", format_spec=""),
                TextToken(") "),
                SubToken("items"),
            ],
        )

    def test_stray_percent_detection(self):
        self.assertTrue(has_stray_percent(tokenize("Save 20% on %@")))
        self.assertFalse(has_stray_percent(tokenize("Save 20%% on %@")))
        # Plain text with no format arguments still flags stray percent if inspected directly.
        self.assertFalse(has_args(tokenize("100% ready")))
        self.assertTrue(has_stray_percent(tokenize("100% ready")))

    def test_number_args_assigns_positions_and_rejects_mixed(self):
        numbered = number_args(tokenize("%@ has %lld items"))
        self.assertEqual(
            numbered,
            [
                ArgToken(pos=1, kind="s", format_spec=""),
                TextToken(" has "),
                ArgToken(pos=2, kind="d", format_spec=""),
                TextToken(" items"),
            ],
        )

        with self.assertRaises(CatalogError):
            number_args(tokenize("%1$@ has %lld items"))

        with self.assertRaises(CatalogError):
            number_args(tokenize("%0$@ invalid"))

    def test_number_args_substitution_checks(self):
        with self.assertRaises(CatalogError):
            number_args(tokenize("%#@missing@"))

        ok = number_args(tokenize("%@ uploaded %#@files@"), sub_positions={"files": 2})
        self.assertEqual(ok[0], ArgToken(pos=1, kind="s", format_spec=""))
        self.assertEqual(ok[2], SubToken("files"))

        pos_sub = number_args(tokenize("%1$@ uploaded %2$#@files@"), sub_positions={"files": 2})
        self.assertEqual(pos_sub[2], SubToken("files", pos=2))

        with self.assertRaises(CatalogError):
            number_args(tokenize("%1$@ uploaded %3$#@files@"), sub_positions={"files": 2})

        with self.assertRaises(CatalogError):
            number_args(tokenize("%@ uploaded %#@files@"), sub_positions={"files": 1})

    def test_extract_signature_and_type_conflict(self):
        t1 = number_args(tokenize("%1$@ synced %2$lld items"))
        t2 = number_args(tokenize("%2$lld items synced by %1$@"))
        self.assertEqual(extract_signature([t1, t2]), {1: "s", 2: "d"})

        conflict = number_args(tokenize("%1$lld vs %1$@"))
        with self.assertRaises(CatalogError):
            extract_signature([conflict])

    def test_to_android_format_single_and_positional(self):
        single = number_args(tokenize("Hello %@"))
        self.assertEqual(to_android_format(single, positional=False), "Hello %s")
        self.assertEqual(to_android_format(single, positional=True), "Hello %1$s")

        multi = number_args(tokenize("%2$lld of %1$@ (%3$.2lf%%)"))
        self.assertEqual(to_android_format(multi, positional=True), "%2$d of %1$s (%3$.2f%%)")

        with self.assertRaises(CatalogError):
            to_android_format([SubToken("count")], positional=False)

    def test_escape_android_xml(self):
        self.assertEqual(escape_android_xml("Don't stop"), "Don\\'t stop")
        self.assertEqual(escape_android_xml('Say "hi" & <go>'), 'Say \\"hi\\" &amp; &lt;go&gt;')
        self.assertEqual(escape_android_xml("Line 1\nLine 2\tEnd"), "Line 1\\nLine 2\\tEnd")
        self.assertEqual(escape_android_xml("@handle"), "\\@handle")
        self.assertEqual(escape_android_xml("?query"), "\\?query")
        self.assertEqual(escape_android_xml("  padded  "), '"  padded  "')
        self.assertEqual(escape_android_xml("two  spaces"), '"two  spaces"')
        with self.assertRaises(CatalogError):
            escape_android_xml("bad\x07bell")


if __name__ == "__main__":
    unittest.main()
