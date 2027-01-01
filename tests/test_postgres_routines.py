import os
from pathlib import Path
import unittest
import uuid


@unittest.skipUnless(os.environ.get('POSTGRES_TEST_DSN'), 'POSTGRES_TEST_DSN is not configured')
class PostgresRoutineTests(unittest.TestCase):
    def setUp(self):
        import psycopg

        self.conn = psycopg.connect(os.environ['POSTGRES_TEST_DSN'])
        self.addCleanup(self.conn.close)
        self.addCleanup(self.conn.rollback)
        self.schema = 'kb_test_' + uuid.uuid4().hex
        self.dbo = 'kb_dbo_' + uuid.uuid4().hex
        self.conn.execute('CREATE SCHEMA ' + self.schema)
        self.conn.execute('''
            CREATE TABLE {s}.item (id integer PRIMARY KEY, lang_count integer, hypernym integer);
            CREATE TABLE {s}.category (
                item integer PRIMARY KEY, hypernym integer, seq integer, title text,
                title_mono text, title_monos text, h_count integer, depth smallint,
                place smallint, hilbert_order smallint, hilbert_base64 varchar(1)
            );
            CREATE TABLE {s}.language (
                code text PRIMARY KEY, rank smallint, name text, name_local text,
                articles integer, speakers integer
            );
            CREATE TABLE {s}.article (item integer, language text, title text);
            CREATE TABLE {s}.title (wikidata integer PRIMARY KEY, stale text);
            INSERT INTO {s}.item VALUES (1,100,10), (2,25,11), (10,30,NULL), (11,20,NULL);
            INSERT INTO {s}.category (item, hypernym, seq, title, title_mono, title_monos)
                VALUES (10,NULL,1,'Root','R','R'), (11,10,2,'Child','C','C');
            INSERT INTO {s}.language VALUES
                ('en',1,'English','English',1000,1),
                ('simple',2,'Simple','Simple',500,1),
                ('es',3,'Spanish','Español',800,1);
            INSERT INTO {s}.article VALUES
                (1,'en','Water'), (1,'simple','Water'), (1,'es','Agua'),
                (2,'en','Food'), (2,'simple','Food'), (2,'es','Comida');
            INSERT INTO {s}.title VALUES (999,'stale');
        '''.format(s=self.schema))
        script = (Path(__file__).resolve().parents[1] / 'sql' / 'postgres-routines.sql').read_text()
        script = script.replace('CREATE SCHEMA IF NOT EXISTS dbo;', 'CREATE SCHEMA ' + self.dbo + ';')
        script = script.replace('dbo.', self.dbo + '.').replace('wiki.', self.schema + '.')
        self.conn.execute(script)

    def test_title_rebuild_and_ladder(self):
        count = self.conn.execute('SELECT {}.spcreatetabletitle()'.format(self.schema)).fetchone()[0]
        self.assertEqual(count, 4)
        row = self.conn.execute(
            'SELECT en, es FROM {}.title WHERE wikidata = 1'.format(self.schema)
        ).fetchone()
        self.assertEqual(row, ('Water', 'Agua'))
        self.assertEqual(self.conn.execute(
            'SELECT gcount FROM {}.spviewitemsonladder() WHERE lvl = 1'.format(self.schema)
        ).fetchone()[0], 1)

    def test_hierarchy_and_ranking_updates(self):
        count = self.conn.execute(
            'SELECT count(*) FROM {}.spviewhierarchy()'.format(self.schema)
        ).fetchone()[0]
        self.assertEqual(count, 2)
        self.assertEqual(self.conn.execute(
            'SELECT h_count, depth FROM {}.category WHERE item = 11'.format(self.schema)
        ).fetchone(), (1, 1))
        self.assertEqual(self.conn.execute(
            'SELECT count(*) FROM {}.spviewlanguageranking()'.format(self.schema)
        ).fetchone()[0], 3)
        self.assertEqual(self.conn.execute(
            'SELECT rank FROM {}.language WHERE code = %s'.format(self.schema), ('en',)
        ).fetchone()[0], 1)

    def test_scalar_functions_and_unsupported_pattern(self):
        from psycopg.errors import RaiseException

        self.assertEqual(self.conn.execute(
            'SELECT {}.removeparen(%s), {}.removepattern(%s, %s)'.format(self.dbo, self.dbo),
            ('Alpha (beta) gamma', 'Abc DEF', '%[a-z]%')
        ).fetchone(), ('Alpha gamma', ' '))
        with self.assertRaises(RaiseException) as raised:
            self.conn.execute('SELECT {}.removepattern(%s, %s)'.format(self.dbo), ('abc', '%b%'))
        self.assertIn('Unsupported SQL Server PATINDEX pattern', str(raised.exception))


if __name__ == '__main__':
    unittest.main()
