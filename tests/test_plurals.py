"""Tests for CLDR cardinal plural rules and BCP-47 Android locale folder mapping."""

import unittest

from xcstrings_bridge.plurals import (
    android_values_dir,
    canonicalize_locale,
    plural_rule_for,
    validate_plural_quantities,
)


class PluralsAndLocaleTests(unittest.TestCase):
    def test_canonicalize_locale(self):
        self.assertEqual(canonicalize_locale("zh_hans"), "zh-Hans")
        self.assertEqual(canonicalize_locale("zh-hant-tw"), "zh-Hant-TW")
        self.assertEqual(canonicalize_locale("pt_br"), "pt-BR")
        self.assertEqual(canonicalize_locale("ES-mx"), "es-MX")
        self.assertEqual(canonicalize_locale("es-419"), "es-419")
        with self.assertRaises(ValueError):
            canonicalize_locale("   ")

    def test_android_values_dir_mapping(self):
        self.assertEqual(android_values_dir("en"), "values")
        self.assertEqual(android_values_dir("es"), "values-es")
        self.assertEqual(android_values_dir("de"), "values-de")
        self.assertEqual(android_values_dir("pt-BR"), "values-pt-rBR")
        self.assertEqual(android_values_dir("es-MX"), "values-es-rMX")
        self.assertEqual(android_values_dir("en-GB"), "values-en-rGB")
        self.assertEqual(android_values_dir("zh-Hans"), "values-b+zh+Hans")
        self.assertEqual(android_values_dir("zh-Hant"), "values-b+zh+Hant")
        self.assertEqual(android_values_dir("zh-Hant-TW"), "values-b+zh+Hant+TW")
        self.assertEqual(android_values_dir("es-419"), "values-b+es+419")
        self.assertEqual(android_values_dir("sr-Latn"), "values-b+sr+Latn")
        self.assertEqual(android_values_dir("fil"), "values-b+fil")

        # Non-English source language becomes base values/.
        self.assertEqual(android_values_dir("de", source_language="de"), "values")
        self.assertEqual(android_values_dir("en", source_language="de"), "values-en")

    def test_cldr_plural_rules_and_fallbacks(self):
        self.assertEqual(plural_rule_for("en").required, frozenset({"one", "other"}))
        self.assertEqual(plural_rule_for("de").allowed, frozenset({"one", "other"}))
        self.assertEqual(plural_rule_for("es-MX").allowed, frozenset({"one", "many", "other"}))
        self.assertEqual(plural_rule_for("fr-CA").allowed, frozenset({"one", "many", "other"}))
        self.assertEqual(plural_rule_for("pt-BR").required, frozenset({"one", "other"}))
        self.assertEqual(
            plural_rule_for("uk").required,
            frozenset({"one", "few", "many", "other"}),
        )
        self.assertEqual(
            plural_rule_for("pl").required,
            frozenset({"one", "few", "many", "other"}),
        )
        self.assertEqual(
            plural_rule_for("ru").required,
            frozenset({"one", "few", "many", "other"}),
        )
        self.assertEqual(plural_rule_for("cs").required, frozenset({"one", "few", "other"}))
        self.assertEqual(
            plural_rule_for("cs").allowed,
            frozenset({"one", "few", "many", "other"}),
        )
        self.assertEqual(plural_rule_for("ja").allowed, frozenset({"other"}))
        self.assertEqual(plural_rule_for("ko").allowed, frozenset({"other"}))
        self.assertEqual(plural_rule_for("zh-Hans-CN").allowed, frozenset({"other"}))
        self.assertEqual(
            plural_rule_for("ar").required,
            frozenset({"zero", "one", "two", "few", "many", "other"}),
        )

        # Unknown locale gracefully requires 'other' and allows any standard CLDR category.
        unknown = plural_rule_for("xx-ZZ")
        self.assertEqual(unknown.required, frozenset({"other"}))
        self.assertIn("few", unknown.allowed)

    def test_validate_plural_quantities(self):
        missing, disallowed = validate_plural_quantities("en", ["zero", "one", "other"])
        self.assertEqual(missing, [])
        self.assertEqual(disallowed, ["zero"])

        missing, disallowed = validate_plural_quantities("uk", ["one", "other"])
        self.assertEqual(missing, ["few", "many"])
        self.assertEqual(disallowed, [])

        missing, disallowed = validate_plural_quantities("zh-Hans", ["one", "other"])
        self.assertEqual(missing, [])
        self.assertEqual(disallowed, ["one"])

        missing, disallowed = validate_plural_quantities("ar", ["one", "other", "bogus"])
        self.assertEqual(missing, ["zero", "two", "few", "many"])
        self.assertEqual(disallowed, ["bogus"])


if __name__ == "__main__":
    unittest.main()
