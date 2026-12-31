import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# query.py connects to SQL Server on import; replace the driver for these tests.
real_pyodbc = sys.modules.get('pyodbc')
sys.modules['pyodbc'] = MagicMock()
try:
    with patch.dict(os.environ, {'SQL_READ': 'unused'}), patch('environs.Env.read_env'):
        from src.query import Query
finally:
    if real_pyodbc is None:
        del sys.modules['pyodbc']
    else:
        sys.modules['pyodbc'] = real_pyodbc


class SqlInjectionTests(unittest.TestCase):
    def test_language_codes_are_passed_as_parameters(self):
        qlang, alang = "' OR '1'='1", "';SHUTDOWN;"
        cursor = MagicMock()
        cursor.execute.return_value.fetchall.return_value = []
        with patch.object(Query, 'conn') as conn:
            conn.cursor.return_value = cursor
            Query.get_item_by_level((1, 95, 320), ['0'], qlang, alang, [])
            Query.get_similar_titles(283, 'Water', alang, 4)
            Query.get_fuzzy_level((1, 95, 320), ['0'], qlang, alang, [], 4, True)

        self.assertTrue(cursor.execute.call_args_list)
        for call in cursor.execute.call_args_list:
            sql, params = call[0]
            self.assertNotIn(qlang, sql)
            self.assertNotIn(alang, sql)
            self.assertEqual(sql.count('?'), len(params))


if __name__ == '__main__':
    unittest.main()
