import sys
import types
import unittest
from unittest.mock import MagicMock, patch

# quiz.py connects to a database backend on import; replace it for these tests.
with patch.dict(sys.modules, {'src.query_postgres': types.SimpleNamespace(Query=None)}):
    from src import quiz


def description_question(difficulty, wrong_titles):
    query = MagicMock()
    question = (1, 10, 'Agua', 'Water', 'Water', 'Water', -1)
    query.get_fuzzy_level.return_value = [question] + [
        (number, 10, '', '', title, '', 1) for number, title in enumerate(wrong_titles, 2)
    ]
    query.get_similar_titles.return_value = ['Water']
    with patch.object(quiz, 'Query', query):
        return quiz.Quiz.run_fuzzy_level(1, {'1': []}, 'es', 'en', [], difficulty, has_answer=True)


class DescriptionModeChoiceTests(unittest.TestCase):
    def test_small_language_returns_the_choices_it_has(self):
        for wrong_titles in (['Fire', 'Stone'], []):
            result = description_question(8, wrong_titles)
            self.assertEqual(sorted(result['choices']), sorted(wrong_titles + ['Water']))
            self.assertEqual(result['choices'][result['answer']], 'Water')

    def test_enough_titles_returns_the_requested_number(self):
        result = description_question(4, ['Fire', 'Stone', 'Cloud', 'Tree', 'Moon'])
        self.assertEqual(len(result['choices']), 4)
        self.assertEqual(result['choices'][result['answer']], 'Water')


if __name__ == '__main__':
    unittest.main()
