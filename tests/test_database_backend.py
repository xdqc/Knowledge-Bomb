import os
from pathlib import Path
import subprocess
import sys
import unittest


class DatabaseBackendTests(unittest.TestCase):
    def test_missing_postgres_dsn_does_not_fall_back_to_sql_server(self):
        env = os.environ.copy()
        env.pop('POSTGRES_DSN', None)
        env['SQL_READ'] = 'unused'
        result = subprocess.run(
            [sys.executable, '-c', (
                'from unittest.mock import patch\n'
                'with patch("environs.Env.read_env"):\n'
                '    import src.quiz\n'
            )],
            cwd=Path(__file__).resolve().parents[1],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('POSTGRES_DSN', result.stderr)
        self.assertNotIn('pyodbc', result.stderr)


if __name__ == '__main__':
    unittest.main()
