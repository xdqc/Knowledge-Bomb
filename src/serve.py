import re
import time
from flask import Flask, abort, request, jsonify, send_from_directory
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from .quiz import Quiz

app = Flask(__name__, static_folder='../www')
limiter = Limiter(app, key_func=get_remote_address)

# The browser sends an empty code when no language is selected.
LANGUAGE_CODE = re.compile(r'[a-z-]{0,20}')
MAX_ID = 2**31 - 1
LEVELS = {str(level[0]) for level in Quiz.ladder}

# abort() returns an HTML error page. The browser code relies on error responses
# not being valid JSON.
def require(condition, message):
    if not condition:
        abort(400, message)

def is_int(value, low=-MAX_ID, high=MAX_ID):
    return type(value) is int and low <= value <= high

def is_language_code(value):
    return isinstance(value, str) and LANGUAGE_CODE.fullmatch(value) is not None

def is_id_list(value):
    return isinstance(value, list) and all(is_int(v) for v in value)

def json_object(*fields):
    payload = request.get_json(silent=True)
    require(isinstance(payload, dict) and all(f in payload for f in fields),
            'Expected a JSON object with: ' + ', '.join(fields))
    return payload

def game_state():
    state = json_object('lvl', 'board', 'qid', 'qlang', 'alang', 'hypernym',
                        'is_correct', 'difficulty', 'match_mode')
    lvl, board = state['lvl'], state['board']
    require(is_int(lvl, -1, len(LEVELS)), 'Invalid lvl')
    require(isinstance(board, dict) and set(board) <= LEVELS
            and all(is_id_list(ids) for ids in board.values()), 'Invalid board')
    require(lvl <= 0 or set(board) == LEVELS, 'Incomplete board')
    require(is_int(state['qid'], 0), 'Invalid qid')
    require(is_language_code(state['qlang']) and is_language_code(state['alang']),
            'Invalid language code')
    require(is_id_list(state['hypernym']), 'Invalid hypernym')
    require(is_int(state['difficulty']), 'Invalid difficulty')
    return state

@app.route('/', defaults={'path': ''})
def root(path):
    return send_from_directory(app.static_folder, 'index.html')

@app.route('/language')
@limiter.limit('2/second', error_message='chill, knowledge bomber!')
def language():
    lang = request.args.get('lang')
    if lang:
        require(is_language_code(lang) and Quiz.language_exists(lang), 'Unknown language code')
    resp = jsonify(Quiz.get_languages(lang))
    return resp

@app.route('/hypernym')
@limiter.limit('1/second', error_message='chill, knowledge bomber!')
def hypernym():
    qlang, alang = request.args.get('ql'), request.args.get('al')
    require(all(code is None or is_language_code(code) for code in (qlang, alang)),
            'Invalid language code')
    return jsonify(Quiz.get_hypernyms(qlang, alang))

@app.route('/next', methods=['POST'])
@limiter.limit('4/second, 4000/hour', error_message='chill, knowledge bomber!')
@limiter.limit('9000/day', error_message="It's Over 9000!!")
def next():
    return jsonify(Quiz.next_quiz(game_state()))

@app.route('/save-difficulty-level', methods=['POST'])
@limiter.limit('1/second', error_message='chill, knowledge bomber!')
def save_difficulty_level():
    payload = json_object('difficultyLvl')
    require(is_int(payload['difficultyLvl'], 0, 100), 'Invalid difficultyLvl')
    resp = jsonify(payload)
    resp.set_cookie('d', f"{hex(round(time.time()*1e6))[:2:-1]}{hex(payload['difficultyLvl'])[2:]}", max_age=3600*24*300)
    return resp

@app.route('/save-languages', methods=['POST'])
@limiter.limit('1/second', error_message='chill, knowledge bomber!')
def save_languages():
    payload = json_object('alang', 'qlang', 'mode')
    require(is_language_code(payload['alang']) and is_language_code(payload['qlang']),
            'Invalid language code')
    require(is_int(payload['mode'], 0, 2), 'Invalid mode')
    resp = jsonify(payload)
    resp.set_cookie('l', f"{payload['alang']}+{payload['qlang']}+{payload['mode']}", max_age=3600*24*300)
    return resp

@app.route('/heartbeat')
def heartbeat():
    return jsonify({'status': 'healthy'})

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=80, debug=False)
