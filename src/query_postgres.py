import psycopg
from environs import Env


class Query:
    env = Env()
    env.read_env()
    conn_str = env('POSTGRES_DSN')

    @classmethod
    def execute(cls, sql, params=()):
        with psycopg.connect(cls.conn_str) as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
                return cursor.fetchall()

    @classmethod
    def get_languages(cls):
        rows = cls.execute("""
            SELECT code, name_local, label_question, label_answer,
                   label_difficulty, label_gametitle, label_mode, label_m0,
                   label_m1, label_m2, coord_x, coord_y
            FROM wiki.language ORDER BY rank LIMIT 320
        """)
        keys = ('value', 'text', 'label_q', 'label_a', 'label_s', 'label_t',
                'label_m', 'label_m0', 'label_m1', 'label_m2', 'coord_x', 'coord_y')
        return [dict(zip(keys, row)) for row in rows]

    @classmethod
    def language_exists(cls, code):
        return bool(cls.execute('SELECT 1 FROM wiki.language WHERE code = %s', (code,)))

    @classmethod
    def get_language_names(cls, lang):
        rows = cls.execute("""
            SELECT l.code,
                   TRIM(REPLACE(REPLACE(COALESCE(a.title, l.name),
                        (SELECT langfix FROM wiki.language WHERE code = %s), ''), '()', '')),
                   CASE WHEN a.title IS NULL THEN -l.coord_x ELSE l.coord_x END,
                   CASE WHEN a.title IS NULL THEN -l.coord_y ELSE l.coord_y END
            FROM wiki.language l
            LEFT JOIN wiki.article a ON a.item = l.item AND a.language = %s
            ORDER BY CASE WHEN a.title IS NULL THEN 1 ELSE 0 END, 2, l.name
        """, (lang, lang))
        return [{'value': row[0], 'text': row[1].capitalize(),
                 'coord_x': row[2], 'coord_y': row[3]} for row in rows]

    @classmethod
    def get_hypernyms(cls, qlang, alang):
        rows = cls.execute("""
            SELECT DISTINCT i.hypernym, e.title, a.title, q.title, c.depth,
                   c.place, c.hilbert_order, c.title_mono, c.hexagram
            FROM wiki.item i
            LEFT JOIN wiki.article e ON e.item = i.hypernym AND e.language = 'en'
            LEFT JOIN wiki.article a ON a.item = i.hypernym AND a.language = %s
            LEFT JOIN wiki.article q ON q.item = i.hypernym AND q.language = %s
            JOIN wiki.category c ON c.item = i.hypernym
            WHERE e.title IS NOT NULL
            ORDER BY c.place
        """, (alang, qlang))
        return [{'value': h[0], 'texts': [h[1], h[2], h[3]], 'depth': h[4],
                 'place': h[5], 'hilbert_order': h[6], 'ideogram': h[7],
                 'hexagram': h[8]} for h in rows if h[0]]

    @classmethod
    def get_item_by_level(cls, lv, played_correct, qlang, alang, hypernyms=None):
        categories = [h for h in (hypernyms or []) if h > 0]
        rows = cls.execute("""
            SELECT i.id, i.hypernym, q.title, e.title, a.title, a.title_latin
            FROM wiki.item i
            JOIN wiki.article q ON q.item = i.id AND q.language = %s
            JOIN wiki.article e ON e.item = i.id AND e.language = 'en'
            JOIN wiki.article a ON a.item = i.id AND a.language = %s
            WHERE i.lang_count >= %s AND i.lang_count < %s
              AND NOT (i.id = ANY(%s))
              AND (cardinality(%s::integer[]) = 0 OR i.hypernym = ANY(%s::integer[]))
            ORDER BY random() LIMIT 1
        """, (qlang, alang, lv[1], lv[2], [int(i) for i in played_correct],
              categories, categories))
        return rows[0] if rows else None

    @classmethod
    def get_similar_titles(cls, item, a_title_latin, alang, difficulty):
        with psycopg.connect(cls.conn_str) as conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT title, soundexo, soundexr FROM wiki.article
                    WHERE item = %s AND language = %s
                """, (item, alang))
                answer = cursor.fetchone()
                if answer is None:
                    raise ValueError('Answer article is missing')
                cursor.execute("""
                    SELECT title, weight FROM (
                      (SELECT title, ln(abs(item::bigint - %s) + 1) *
                                     (floor(random() * 31) + 1) AS weight
                       FROM wiki.article
                       WHERE language = %s AND soundexo = %s AND soundexo <> '0000'
                       ORDER BY weight LIMIT %s)
                      UNION
                      (SELECT title, ln(abs(item::bigint - %s) + 1) *
                                     (floor(random() * 255) + 1) AS weight
                       FROM wiki.article
                       WHERE language = %s AND soundexr = %s
                       ORDER BY weight LIMIT %s)
                    ) matches ORDER BY weight
                """, (item, alang, answer[1], difficulty,
                      item, alang, answer[2], difficulty))
                result = [answer[0]]
                for row in cursor:
                    if row[0] not in result:
                        result.append(row[0])
                if len(result) < difficulty:
                    cursor.execute("""
                        SELECT title FROM wiki.article WHERE language = %s
                        ORDER BY abs(item::bigint - %s) * (floor(random() * 127) + 1)
                        OFFSET 1 LIMIT %s
                    """, (alang, item, difficulty))
                    for row in cursor:
                        if row[0] not in result:
                            result.append(row[0])
                return result[:difficulty]

    @classmethod
    def get_fuzzy_level(cls, lv, played_correct, qlang, alang, hypernyms,
                        difficulty, has_answer):
        categories = [h for h in hypernyms if h > 0]
        join = 'JOIN' if has_answer else 'LEFT JOIN'
        with psycopg.connect(cls.conn_str) as conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT i.id, i.hypernym, q.title, e.title, a.title,
                           a.title_latin, -1
                    FROM wiki.item i
                    JOIN wiki.article q ON q.item = i.id AND q.language = %s
                    LEFT JOIN wiki.article e ON e.item = i.id AND e.language = 'en'
                    """ + join + """ wiki.article a ON a.item = i.id AND a.language = %s
                    WHERE i.lang_count >= %s AND i.lang_count < %s
                      AND NOT (i.id = ANY(%s))
                      AND (cardinality(%s::integer[]) = 0 OR i.hypernym = ANY(%s::integer[]))
                    ORDER BY random() LIMIT 1
                """, (qlang, alang, lv[1], lv[2], [int(i) for i in played_correct],
                      categories, categories))
                question = cursor.fetchone()
                if question is None:
                    return None
                cursor.execute("""
                    SELECT i.id, i.hypernym, '', '', a.title, '', 1
                    FROM wiki.item i
                    JOIN wiki.article a ON a.item = i.id AND a.language = %s
                    WHERE i.lang_count >= %s AND i.lang_count < %s
                      AND (cardinality(%s::integer[]) = 0 OR NOT (i.hypernym = ANY(%s::integer[])))
                    ORDER BY random() LIMIT %s
                """, (alang, int(lv[1] * 0.4), int(lv[2] * 2),
                      categories, categories, difficulty - 1))
                return [question] + cursor.fetchall()
