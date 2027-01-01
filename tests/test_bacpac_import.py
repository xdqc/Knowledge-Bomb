import datetime
import io
import unittest
from unittest.mock import MagicMock, patch

from scripts.migrate_bacpac import Digest, copy_line, main, read_value


class BacpacImportTests(unittest.TestCase):
    def test_numeric_null_and_datetime(self):
        self.assertIsNone(read_value(io.BytesIO(b"\xff"), ("x", "int", True, None)))
        self.assertEqual(read_value(io.BytesIO(b"\x04\x2a\x00\x00\x00"),
                                    ("x", "int", True, None)), 42)
        self.assertEqual(read_value(io.BytesIO(b"\x04\x01\x00\x3c\x00"),
                                    ("x", "smalldatetime", True, None)),
                         datetime.datetime(1900, 1, 2, 1))
        with self.assertRaises(ValueError):
            read_value(io.BytesIO(b"\xff"), ("x", "int", False, None))

    def test_unicode_lengths_and_nulls(self):
        self.assertEqual(read_value(io.BytesIO(b"\x02\x00\xe9\x00"),
                                    ("x", "nvarchar", True, 50)), "é")
        self.assertEqual(read_value(io.BytesIO(b"\x02\x00\x00\x00\x00\x00\x00\x00\xe9\x00"),
                                    ("x", "nvarchar", True, -1)), "é")
        self.assertIsNone(read_value(io.BytesIO(b"\xff" * 8), ("x", "nvarchar", True, -1)))
        with self.assertRaises(ValueError):
            read_value(io.BytesIO(b"\x03\x00"), ("x", "nvarchar", True, 50))

    def test_copy_escaping_and_order_independent_digest(self):
        self.assertEqual(copy_line([None, r"\N", "a\tb\nc", ""]), b"\\N\t\\\\N\ta\\tb\\nc\t\n")
        first, second = Digest(), Digest()
        for value in (b"a\n", b"b\n"):
            first.add(value)
        for value in (b"b\n", b"a\n"):
            second.add(value)
        self.assertEqual(first.result(), second.result())
        second.add(b"a\n")
        self.assertNotEqual(first.result(), second.result())

    def test_verify_mode_reads_existing_database_without_loading(self):
        process = MagicMock()
        process.stdout = io.BytesIO(b"1\n")
        process.wait.return_value = 0
        columns = [('id', 'int', False, None)]
        with patch('sys.argv', ['migrate_bacpac.py', 'backup.bacpac', '--verify']), \
             patch('scripts.migrate_bacpac.zipfile.ZipFile'), \
             patch('scripts.migrate_bacpac.schema_from_backup', return_value={'item': columns}), \
             patch('scripts.migrate_bacpac.rows', return_value=iter([[1]])), \
             patch('scripts.migrate_bacpac.subprocess.Popen', return_value=process) as popen:
            main()
        self.assertEqual(popen.call_count, 1)
        self.assertIn('COPY wiki."item" TO STDOUT', popen.call_args.args[0][-1])


if __name__ == "__main__":
    unittest.main()
