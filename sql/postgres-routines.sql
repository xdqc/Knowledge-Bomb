-- PostgreSQL counterparts of the routines in the BACPAC. See the migration
-- documentation before invoking the routines that rebuild or update tables.
CREATE SCHEMA IF NOT EXISTS dbo;

CREATE OR REPLACE FUNCTION dbo.removeparen(value text)
RETURNS text LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    result text := '';
    filtered text := '';
    depth integer := 0;
    current_char text;
    previous_char text := '';
    i integer;
BEGIN
    IF value IS NULL THEN
        RETURN '';
    END IF;
    FOR i IN 1..LEAST(length(rtrim(value)), 100) LOOP
        current_char := substr(value, i, 1);
        IF current_char = '(' THEN
            depth := depth + 1;
        ELSIF previous_char = ')' THEN
            depth := depth - 1;
        END IF;
        IF depth = 0 THEN
            filtered := filtered || current_char;
        END IF;
        previous_char := current_char;
    END LOOP;
    FOR i IN 1..length(filtered) LOOP
        current_char := substr(filtered, i, 1);
        IF current_char <> ' ' OR COALESCE(NULLIF(substr(filtered, i + 1, 1), ''), ' ') NOT IN ('.', ' ') THEN
            result := result || current_char;
        END IF;
    END LOOP;
    RETURN result;
END;
$$;

CREATE OR REPLACE FUNCTION wiki.removeparen(value text)
RETURNS text LANGUAGE sql IMMUTABLE AS $$
    SELECT dbo.removeparen(value)
$$;

CREATE OR REPLACE FUNCTION dbo.removepattern(value text, pattern text)
RETURNS text LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    IF value IS NULL OR pattern IS NULL THEN
        RETURN NULL;
    ELSIF pattern = '%[a-z]%' THEN
        RETURN regexp_replace(value, '[A-Za-z]', '', 'g');
    ELSIF pattern = '%[^　]%' THEN
        RETURN regexp_replace(value, '[^　]', '', 'g');
    END IF;
    RAISE EXCEPTION 'Unsupported SQL Server PATINDEX pattern: %', pattern;
END;
$$;

CREATE OR REPLACE FUNCTION wiki.spviewitemsonladder()
RETURNS TABLE(lvl integer, lo integer, hi integer, gcount bigint)
LANGUAGE sql STABLE AS $$
    SELECT ladder.lvl, ladder.lo, ladder.hi, count(*)
    FROM (VALUES
        (1,95,320), (2,80,110), (3,72,90), (4,64,75), (5,58,66),
        (6,54,62), (7,51,58), (8,48,54), (9,46,51), (10,44,48),
        (11,42,46), (12,39,43), (13,38,41), (14,36,39), (15,35,38),
        (16,34,37), (17,33,35), (18,32,34), (19,31,33), (20,30,32),
        (21,29,31), (22,28,30), (23,27,29), (24,27,28), (25,26,27),
        (26,25,26), (27,24,25), (28,23,24), (29,22,23), (30,21,22),
        (31,20,21), (32,4,20)
    ) AS ladder(lvl, lo, hi)
    JOIN wiki.item i ON i.lang_count >= ladder.lo AND i.lang_count < ladder.hi
    GROUP BY ladder.lvl, ladder.lo, ladder.hi
    ORDER BY ladder.lvl
$$;

CREATE OR REPLACE FUNCTION wiki.spcreatetabletitle()
RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE
    lang record;
    result bigint;
BEGIN
    DROP TABLE IF EXISTS wiki.title;
    CREATE TABLE wiki.title (
        wikidata integer PRIMARY KEY, lang_count integer, hypernym integer
    );
    INSERT INTO wiki.title SELECT id, lang_count, hypernym FROM wiki.item;
    FOR lang IN
        SELECT DISTINCT ON (l.rank) l.code FROM wiki.language l ORDER BY l.rank, l.code
    LOOP
        EXECUTE format('ALTER TABLE wiki.title ADD COLUMN %I text', lang.code);
        EXECUTE format(
            'UPDATE wiki.title t SET %I = a.title FROM wiki.article a WHERE a.item = t.wikidata AND a.language = %L',
            lang.code, lang.code
        );
    END LOOP;
    SELECT count(*) INTO result FROM wiki.title;
    RETURN result;
END;
$$;

CREATE OR REPLACE FUNCTION wiki.hierarchy_report()
RETURNS TABLE(item integer, node text, place bigint, depth integer, path text,
              paths text, pathm text, pathf text, h_count bigint, path0 text, temp_md text)
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE tree AS (
        SELECT c.item, c.hypernym, left(c.title, 20)::text AS path,
               left(c.title_monos, 20)::text AS paths,
               left(c.title_mono, 20)::text AS pathm,
               ('/' || c.seq::text)::text AS path0,
               ('/' || left(c.title, 20))::text AS pathf, ''::text AS prefix
        FROM wiki.category c WHERE c.hypernym IS NULL
        UNION ALL
        SELECT c.item, c.hypernym,
               (dbo.removepattern(t.path, '%[a-z]%') || ' ' || left(c.title, 20))::text,
               (dbo.removepattern(t.paths, '%[^　]%') || '　' || left(c.title_monos, 20))::text,
               (dbo.removepattern(t.pathm, '%[^　]%') || '　' || left(c.title_mono, 20))::text,
               (t.path0 || '/' || c.seq::text)::text,
               (t.pathf || '/' || left(c.title, 20))::text,
               (t.prefix || '.')::text
        FROM tree t JOIN wiki.category c ON c.hypernym = t.item
    )
    SELECT t.item, t.prefix || t.item::text, rank() OVER (ORDER BY t.path0),
           length(t.prefix), t.path, t.paths, t.pathm, t.pathf, c.h_count::bigint,
           t.path0,
           rpad(t.prefix || t.item::text, 14, ' ') || rpad(replace(t.pathf, ' ', '_'), 69, ' ')
    FROM tree t JOIN wiki.category c ON c.item = t.item
    WHERE c.h_count > 0
    ORDER BY t.path0
$$;

CREATE OR REPLACE FUNCTION wiki.spviewhierarchy()
RETURNS TABLE(item integer, node text, place bigint, depth integer, path text,
              paths text, pathm text, pathf text, h_count bigint, path0 text, temp_md text)
LANGUAGE plpgsql AS $$
DECLARE
    normal_alphabet constant text := 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
    hilbert_alphabet constant text := 'ADEF678/BCHG549+ONIJ23yxPMLK10zwQRefghuvTSdcjitsUXYbknorVWZalmpq';
BEGIN
    UPDATE wiki.category c
    SET h_count = (SELECT count(*) FROM wiki.item i WHERE i.hypernym = c.item),
        place = NULL, depth = NULL, hilbert_order = NULL, hilbert_base64 = NULL;
    UPDATE wiki.category c
    SET place = r.place, depth = r.depth,
        hilbert_order = strpos(hilbert_alphabet, substr(normal_alphabet, r.place::integer, 1)),
        hilbert_base64 = substr(hilbert_alphabet, r.place::integer, 1)
    FROM wiki.hierarchy_report() r WHERE c.item = r.item;
    RETURN QUERY SELECT * FROM wiki.hierarchy_report();
END;
$$;

CREATE OR REPLACE FUNCTION wiki.language_ranking()
RETURNS TABLE(rank bigint, name_local text, name text, code text, wsm numeric,
              coverage text, q60 bigint, q50 bigint, q40 bigint, q30 bigint,
              q20 bigint, articles integer, solidness text, speakers integer)
LANGUAGE sql STABLE AS $$
    WITH stats AS (
        SELECT a.language,
               sum(i.lang_count::bigint * i.lang_count) FILTER (WHERE i.lang_count >= 20)::double precision AS weighted,
               count(*) FILTER (WHERE i.lang_count >= 60) AS q60,
               count(*) FILTER (WHERE i.lang_count >= 50) AS q50,
               count(*) FILTER (WHERE i.lang_count >= 40) AS q40,
               count(*) FILTER (WHERE i.lang_count >= 30) AS q30,
               count(*) FILTER (WHERE i.lang_count >= 20) AS q20
        FROM wiki.article a JOIN wiki.item i ON i.id = a.item GROUP BY a.language
    ), denominators AS (
        SELECT (SELECT sum(i.lang_count::bigint * i.lang_count)::double precision
                FROM wiki.article a JOIN wiki.item i ON i.id = a.item
                WHERE a.language = 'en') AS english_weight,
               (SELECT s.weighted FROM stats s WHERE s.language = 'simple') AS simple_weight,
               (SELECT l.articles FROM wiki.language l WHERE l.code = 'simple') AS simple_articles
    )
    SELECT rank() OVER (ORDER BY s.weighted DESC NULLS LAST, l.code),
           l.name_local::text, l.name::text, l.code::text,
           round(sqrt(s.weighted)::numeric, 2),
           to_char((s.weighted / d.english_weight * 100)::numeric, 'FM999999999990.00') || '%',
           COALESCE(s.q60, 0), COALESCE(s.q50, 0), COALESCE(s.q40, 0),
           COALESCE(s.q30, 0), COALESCE(s.q20, 0), l.articles,
           to_char((s.weighted / d.simple_weight * d.simple_articles * 0.618 / l.articles * 100)::numeric,
                   'FM999999999990.00') || '%',
           l.speakers
    FROM wiki.language l LEFT JOIN stats s ON s.language = l.code CROSS JOIN denominators d
    ORDER BY s.weighted DESC NULLS LAST, l.code
    LIMIT 1000
$$;

CREATE OR REPLACE FUNCTION wiki.spviewlanguageranking()
RETURNS TABLE(rank bigint, name_local text, name text, code text, wsm numeric,
              coverage text, q60 bigint, q50 bigint, q40 bigint, q30 bigint,
              q20 bigint, articles integer, solidness text, speakers integer)
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE wiki.language l SET rank = r.rank
    FROM wiki.language_ranking() r WHERE l.code = r.code;
    RETURN QUERY SELECT * FROM wiki.language_ranking();
END;
$$;
