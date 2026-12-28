"""End-to-end tests for compiling .xcstrings catalogs to Android XML resources."""

import json
import pathlib
import tempfile
import unittest
import xml.etree.ElementTree as ET

from xcstrings_bridge.cli import main
from xcstrings_bridge.compiler import Catalog, DEFAULT_OUT_FILENAME
from xcstrings_bridge.naming import resource_name

EXAMPLE_CATALOG = pathlib.Path(__file__).resolve().parent.parent / "examples" / "Localizable.xcstrings"


def _write_catalog(tmp: pathlib.Path, data: dict) -> pathlib.Path:
    p = tmp / "Localizable.xcstrings"
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


class CompilerTests(unittest.TestCase):
    def test_compile_example_catalog_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = pathlib.Path(tmp) / "res"
            rc = main(["compile", "--catalog", str(EXAMPLE_CATALOG), "--out", str(out_dir)])
            self.assertEqual(rc, 0)

            expected_dirs = {
                "values",
                "values-ar",
                "values-de",
                "values-es-rMX",
                "values-uk",
                "values-b+zh+Hans",
            }
            actual_dirs = {p.name for p in out_dir.iterdir() if p.is_dir()}
            self.assertEqual(actual_dirs, expected_dirs)

            # Parse every generated XML file and verify structure.
            base_xml = (out_dir / "values" / DEFAULT_OUT_FILENAME).read_text(encoding="utf-8")
            base_root = ET.fromstring(base_xml)
            strings = {el.get("name"): el for el in base_root.findall("string")}
            plurals = {el.get("name"): el for el in base_root.findall("plurals")}

            # Literal with '%' gets formatted="false".
            offline = strings[resource_name("100% offline")]
            self.assertEqual(offline.get("formatted"), "false")
            self.assertEqual(offline.text, "100% offline")

            # shouldTranslate=false gets translatable="false" only in base values/.
            ver_name = resource_name("v2.4")
            self.assertEqual(strings[ver_name].get("translatable"), "false")
            de_root = ET.fromstring(
                (out_dir / "values-de" / DEFAULT_OUT_FILENAME).read_text(encoding="utf-8")
            )
            self.assertIsNone(de_root.find(f"string[@name='{ver_name}']"))

            # Reordered multi-arg format specifiers keep positional Android placeholders.
            zh_root = ET.fromstring(
                (out_dir / "values-b+zh+Hans" / DEFAULT_OUT_FILENAME).read_text(encoding="utf-8")
            )
            dl_name = resource_name("Downloaded %.1f MB of %@")
            dl_zh = zh_root.find(f"string[@name='{dl_name}']")
            self.assertIsNotNone(dl_zh)
            self.assertEqual(dl_zh.text, "已从 %2$s 下载 %1$.1f MB")

            # Direct plural and substitution plural both emit <plurals>.
            shared_name = resource_name("%@ shared %lld items")
            shared_en = plurals[shared_name]
            en_items = {it.get("quantity"): it.text for it in shared_en.findall("item")}
            self.assertEqual(en_items, {"one": "%1$s shared %2$d item", "other": "%1$s shared %2$d items"})

            # Arabic substitution plural preserves all 6 CLDR categories.
            ar_root = ET.fromstring(
                (out_dir / "values-ar" / DEFAULT_OUT_FILENAME).read_text(encoding="utf-8")
            )
            ar_items = {
                it.get("quantity"): it.text
                for it in ar_root.find(f"plurals[@name='{shared_name}']").findall("item")
            }
            self.assertEqual(set(ar_items), {"zero", "one", "two", "few", "many", "other"})

    def test_stray_percent_errors_on_source_and_drops_on_translation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bad_source = _write_catalog(
                root,
                {
                    "sourceLanguage": "en",
                    "strings": {
                        "Save 20% on %@": {
                            "localizations": {
                                "en": {"stringUnit": {"value": "Save 20% on %@"}},
                            }
                        }
                    },
                },
            )
            cat = Catalog(bad_source)
            self.assertEqual(len(cat.errors), 1)
            self.assertIn("lone '%'", cat.errors[0][1])

            bad_trans = _write_catalog(
                root,
                {
                    "sourceLanguage": "en",
                    "strings": {
                        "Save 20%% on %@": {
                            "localizations": {
                                "en": {"stringUnit": {"value": "Save 20%% on %@"}},
                                "de": {"stringUnit": {"value": "Spare 20% auf %@"}},
                            }
                        }
                    },
                },
            )
            cat2 = Catalog(bad_trans)
            self.assertEqual(cat2.errors, [])
            entry = cat2.by_key["Save 20%% on %@"]
            self.assertNotIn("de", entry.forms)
            self.assertTrue(any(lang == "de" and "dropped" in msg for lang, msg in entry.notes))

    def test_type_mismatch_drops_translation_and_multi_plural_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            p = _write_catalog(
                root,
                {
                    "sourceLanguage": "en",
                    "strings": {
                        "%@ completed %lld tasks": {
                            "localizations": {
                                "en": {"stringUnit": {"value": "%1$@ completed %2$lld tasks"}},
                                "es": {"stringUnit": {"value": "%lld tareas completadas por %@"}},
                            }
                        },
                        "%lld files in %lld folders": {
                            "localizations": {
                                "en": {
                                    "stringUnit": {"value": "%#@files@ in %#@folders@"},
                                    "substitutions": {
                                        "files": {
                                            "argNum": 1,
                                            "formatSpecifier": "lld",
                                            "variations": {
                                                "plural": {
                                                    "one": {"stringUnit": {"value": "%arg file"}},
                                                    "other": {"stringUnit": {"value": "%arg files"}},
                                                }
                                            },
                                        },
                                        "folders": {
                                            "argNum": 2,
                                            "formatSpecifier": "lld",
                                            "variations": {
                                                "plural": {
                                                    "one": {"stringUnit": {"value": "%arg folder"}},
                                                    "other": {"stringUnit": {"value": "%arg folders"}},
                                                }
                                            },
                                        },
                                    },
                                }
                            }
                        },
                    },
                },
            )
            cat = Catalog(p)
            self.assertEqual(cat.errors, [])
            # Spanish had unnumbered %lld before %@, swapping types -> dropped.
            entry = cat.by_key["%@ completed %lld tasks"]
            self.assertNotIn("es", entry.forms)
            self.assertTrue(any(lang == "es" and "dropped" in msg for lang, msg in entry.notes))
            # Multi-plural skipped cleanly.
            self.assertEqual(len(cat.skipped), 1)
            self.assertEqual(cat.skipped[0][0], "%lld files in %lld folders")

    def test_cldr_plural_filtering_and_filling(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            p = _write_catalog(
                root,
                {
                    "sourceLanguage": "en",
                    "strings": {
                        "%lld photos": {
                            "localizations": {
                                "en": {
                                    "variations": {
                                        "plural": {
                                            "zero": {"stringUnit": {"value": "No photos"}},
                                            "one": {"stringUnit": {"value": "%lld photo"}},
                                            "other": {"stringUnit": {"value": "%lld photos"}},
                                        }
                                    }
                                },
                                "uk": {
                                    "variations": {
                                        "plural": {
                                            "one": {"stringUnit": {"value": "%lld фото"}},
                                            "other": {"stringUnit": {"value": "%lld фото"}},
                                        }
                                    }
                                },
                            }
                        }
                    },
                },
            )
            cat = Catalog(p)
            self.assertEqual(cat.errors, [])
            entry = cat.by_key["%lld photos"]
            # English 'zero' is dropped on Android.
            self.assertEqual(set(entry.forms["en"].items), {"one", "other"})
            # Ukrainian missing 'few' and 'many' filled from 'other'.
            self.assertEqual(set(entry.forms["uk"].items), {"one", "few", "many", "other"})
            self.assertTrue(any(lang == "en" and "zero" in msg for lang, msg in entry.notes))
            self.assertTrue(any(lang == "uk" and "few,many" in msg for lang, msg in entry.notes))

    def test_android_only_collision_check_and_custom_source_language(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            p = _write_catalog(
                root,
                {
                    "sourceLanguage": "de",
                    "strings": {
                        "Speichern": {
                            "localizations": {
                                "de": {"stringUnit": {"value": "Speichern"}},
                                "en": {"stringUnit": {"value": "Save"}},
                            }
                        }
                    },
                },
            )
            cat = Catalog(p)
            self.assertEqual(cat.locale_dirs, {"de": "values", "en": "values-en"})

            android_only = root / "strings.xml"
            clash_name = resource_name("Speichern")
            android_only.write_text(
                f'<?xml version="1.0" encoding="utf-8"?>\n'
                f'<resources><string name="{clash_name}">Manual</string></resources>\n',
                encoding="utf-8",
            )
            collisions = cat.check_android_only_collisions(android_only)
            self.assertEqual(len(collisions), 1)
            self.assertIn(clash_name, collisions[0][1])


if __name__ == "__main__":
    unittest.main()
