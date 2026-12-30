import pathlib
import tempfile
import unittest

from xcstrings_bridge.compiler import Catalog


class AtomicWriteTests(unittest.TestCase):
    def test_atomic_write_leaves_no_temp_files(self) -> None:
        sample = pathlib.Path(__file__).resolve().parent.parent / "examples" / "Localizable.xcstrings"
        catalog = Catalog(sample)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = pathlib.Path(tmp)
            counts = catalog.write(out_dir)
            self.assertGreater(len(counts), 0)
            tmp_files = list(out_dir.rglob("*.tmp"))
            self.assertEqual(tmp_files, [])
            self.assertTrue((out_dir / "values" / "catalog_strings.xml").is_file())


if __name__ == "__main__":
    unittest.main()
