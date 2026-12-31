import sys
import types
import unittest
from unittest.mock import patch

# serve.py imports a database backend; replace it for these tests. patch.dict is
# not used here because it would also unload Flask when it exits.
sys.modules['src.query_postgres'] = types.SimpleNamespace(Query=None)
try:
    from src import serve
finally:
    del sys.modules['src.query_postgres']


BOARD = {str(level): [] for level in range(1, 33)}


def state(**changes):
    values = {
        'lvl': 1, 'board': dict(BOARD, **{'1': [283, -42]}), 'qid': 283,
        'qlang': 'es', 'alang': 'en', 'hypernym': [2095], 'is_correct': True,
        'difficulty': 2, 'match_mode': 0,
    }
    values.update(changes)
    return values


class BadRequestTests(unittest.TestCase):
    def setUp(self):
        serve.limiter.enabled = False
        self.addCleanup(setattr, serve.limiter, 'enabled', True)
        patcher = patch.object(serve, 'Quiz')
        self.quiz = patcher.start()
        self.addCleanup(patcher.stop)
        self.quiz.next_quiz.return_value = {}
        self.quiz.get_languages.return_value = []
        self.quiz.get_hypernyms.return_value = []
        self.quiz.language_exists.side_effect = lambda code: code == 'en'
        self.client = serve.app.test_client()

    def test_browser_game_states_are_accepted(self):
        for valid in (
            state(),
            state(lvl=-1, board={}, qid=0, is_correct=False),
            state(lvl=0, board={}, qid=0, hypernym=[]),
            state(qlang='', alang='zh-classical'),
        ):
            self.assertEqual(self.client.post('/next', json=valid).status_code, 200, valid)

    def test_bad_game_states_are_rejected(self):
        incomplete = state()
        del incomplete['qid']
        for bad in (
            incomplete,
            [],
            state(lvl=99),
            state(lvl='1'),
            state(board=None),
            state(board={}),
            state(board=dict(BOARD, extra=[])),
            state(board=dict(BOARD, **{'1': ['283']})),
            state(qid=2**31),
            state(alang=None),
            state(qlang="e'n"),
            state(hypernym=['2095']),
            state(difficulty=2.0),
        ):
            self.assertEqual(self.client.post('/next', json=bad).status_code, 400, bad)
        for body, content_type in (('lvl=1', 'text/plain'), ('{', 'application/json')):
            response = self.client.post('/next', data=body, content_type=content_type)
            self.assertEqual(response.status_code, 400, body)
        self.quiz.next_quiz.assert_not_called()

    def test_language_codes_are_checked(self):
        for url, status in (
            ('/language', 200),
            ('/language?lang=en', 200),
            ('/language?lang=xyz', 400),
            ('/language?lang=%00', 400),
            ('/hypernym?al=en&ql=', 200),
            ('/hypernym?al=%00&ql=en', 400),
        ):
            self.assertEqual(self.client.get(url).status_code, status, url)

    def test_preferences_are_validated(self):
        for url, body, status in (
            ('/save-languages', {'alang': 'en', 'qlang': 'es', 'mode': 0}, 200),
            ('/save-languages', {'alang': 'en', 'qlang': 'es'}, 400),
            ('/save-languages', {'alang': 'en\n', 'qlang': 'es', 'mode': 0}, 400),
            ('/save-languages', {'alang': 'en', 'qlang': 'es', 'mode': None}, 400),
            ('/save-difficulty-level', {'difficultyLvl': 7}, 200),
            ('/save-difficulty-level', {'difficultyLvl': 'x'}, 400),
            ('/save-difficulty-level', None, 400),
        ):
            self.assertEqual(self.client.post(url, json=body).status_code, status, (url, body))


if __name__ == '__main__':
    unittest.main()
