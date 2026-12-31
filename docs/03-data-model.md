# Data model

This reference describes the `wiki` schema used by the application, as observed
in the local SQL Server database on 2026-12-31. Counts and examples are a
snapshot; other databases and future refreshes may differ. The repository does
not contain a complete schema-and-data bootstrap.

For application setup and credentials, see the
[development guide](02-development.md). For the design context, see the
[architecture analysis](01-architecture-analysis.md).

## Entities and relationships

```text
wiki.item                          wiki.language
  id (Wikidata Q-ID)                 code (Wikipedia language code)
  hypernym -------> wiki.item.id     item - - - > wiki.item.id
      |                              rank, names, UI labels, coordinates
      | logical category match
      v
wiki.category                      wiki.article
  item (category Q-ID)               item - - - - > wiki.item.id
  hypernym --> wiki.category.item    language - - > wiki.language.code
  hierarchy and grid metadata        title and phonetic matching fields

wiki.title
  wikidata - - - > wiki.item.id
  one column per language, plus cached item metadata
```

Solid arrows denote the foreign keys observed in the database; dashed arrows
denote application-level relationships that are **not enforced by foreign
keys**. In particular, `item.hypernym` references `item.id`, not
`category.item`. The application joins it to `category.item` when it needs
category metadata.

Q-IDs are stored as integers without the `Q` prefix. A single item may have
many article titles but at most one stored `item.hypernym`. An article is
uniquely identified by the pair `(item, language)`.

## `wiki.item`

One row represents a Wikidata item in the local corpus.

| Column | SQL type | Null? | Meaning |
| --- | --- | --- | --- |
| `id` | `int` | No | Numeric Wikidata Q-ID; primary key. |
| `lang_count` | `int` | No | Stored count of language versions, used for ladder selection. |
| `hypernym` | `int` | Yes | Assigned gameplay category Q-ID; foreign key to `wiki.item.id`. |
| `created` | `smalldatetime` | Yes | Local record creation timestamp. |
| `updated` | `smalldatetime` | Yes | Local record update timestamp. |
| `edited_enwiki` | `date` | Yes | Recorded English Wikipedia last-edit date. |

The ingestion code builds a language-to-title mapping from an English
Wikipedia page, stores its length as `lang_count`, and inserts the associated
article rows. It may also follow Wikidata `instance of` and `subclass of`
relationships to collect hypernyms. The selection criteria and population
process have evolved, so the recorded count should not be assumed to be a
live count of current Wikipedia editions.

The game's [ladder](../src/quiz.py) uses 32 overlapping `lang_count` ranges.
Bounds in the query are lower-inclusive and upper-exclusive. The 64 gameplay
categories are a simplified classification, not a complete representation of
the Wikidata graph.

## `wiki.article`

One row stores the title of an item's Wikipedia article in one language.

| Column | SQL type | Null? | Meaning |
| --- | --- | --- | --- |
| `item` | `int` | No | Item Q-ID; first part of the composite primary key. |
| `language` | `varchar(20)` | No | Wikipedia language code; second part of the composite primary key. |
| `title` | `nvarchar(1000)` | No | Article title as stored for the language. |
| `soundexo` | `char(4)` | No | Soundex code of the transliterated title. |
| `soundexr` | `char(4)` | No | Soundex code of the reversed transliterated title. |
| `title_latin` | `varchar(1000)` | No | Latinized title used in matching. |

In the current ingestion code, `title_latin` is generated with `slugify`, and
the two Soundex fields are calculated by SQL Server. Exact-mode question
generation uses these fields to find similar-sounding answer choices; it falls
back to other titles if necessary. See
[`prepare_insert_articles`](../data/popwiki.py) and
[`get_similar_titles`](../src/query.py).

There is no database foreign key from `article.item` to `item.id` or from
`article.language` to `language.code`. The composite primary key prevents
duplicate article rows for the same item and language.

### Example: water

In the local snapshot, item `283` is Wikidata `Q283`:

| Field | Value |
| --- | --- |
| `item.lang_count` | 272 |
| `item.hypernym` | `79529` |
| Category title | Chemical substance |

The same item has, among others, these article records:

| `language` | `title` | `title_latin` | `soundexo` | `soundexr` |
| --- | --- | --- | --- | --- |
| `en` | Water | Water | W360 | R300 |
| `es` | Agua | Agua | A200 | A200 |
| `fr` | Eau | Eau | E000 | U000 |

These are article titles associated with the same item, not an assertion that
every pair of titles is a perfect translation in every context.

## `wiki.language`

One row describes a language option and its display metadata.

| Column | SQL type | Null? | Meaning |
| --- | --- | --- | --- |
| `id` | `int` | No | Language row identifier; not a primary key in the inspected database. |
| `item` | `int` | No | Wikidata Q-ID for the language concept. |
| `code` | `varchar(20)` | No | Wikipedia language code; unique index. |
| `rank` | `smallint` | No | Stored ordering used by the language picker. |
| `name` | `varchar(50)` | No | Language name. |
| `name_local` | `nvarchar(200)` | No | Local-language display name. |
| `articles` | `int` | Yes | Stored total Wikipedia article statistic, not the number of rows in `wiki.article`. |
| `speakers` | `int` | Yes | Stored speaker statistic, documented in thousands. |
| `coord_x`, `coord_y` | `smallint` | Yes | Coordinates for the two-dimensional language map. |
| `langfix` | `nvarchar(50)` | No | Text removed when constructing translated language names. |
| `label_question`, `label_answer`, `label_difficulty` | `nvarchar(500)` | Yes | Localized UI labels. |
| `label_gametitle`, `label_mode` | `nvarchar(100)` | Yes | Localized game title and mode label. |
| `label_m0`, `label_m1`, `label_m2`, `label_m3` | `nvarchar(50)` | Yes | Localized mode labels. |

`code` is unique in the inspected database; `id` and `item` are not declared
primary keys there. `language.item` is used to look up translated language
names through `wiki.article`.

The default `/language` query returns the first **320** rows ordered by rank,
while the inspected table has 322 rows. The translated-name query does not use
that same limit. It negates returned coordinates when a translated title is
missing, allowing the client to distinguish fallback names from available
translations.

The [language-ranking procedure](../sql/spViewLanguageRanking.sql) calculates
coverage statistics from the curated corpus and updates the stored ranks. Its
ranking methodology is discussed in the
[language-ranking documentation](languages-ranking.md).

## `wiki.category`

One row describes a node of the gameplay category hierarchy.

| Column | SQL type | Null? | Meaning |
| --- | --- | --- | --- |
| `item` | `int` | No | Category Wikidata Q-ID; primary key. |
| `hypernym` | `int` | Yes | Parent category Q-ID; self-referencing foreign key. |
| `seq` | `int` | Yes | Sibling ordering used to construct hierarchy paths. |
| `title` | `nvarchar(1000)` | Yes | Category title. |
| `title_mono`, `title_monos` | `nvarchar(50)` | Yes | Compact labels used in hierarchy and grid representations. |
| `h_count` | `int` | Yes | Stored count of items directly assigned to the category when last computed. |
| `depth`, `place` | `smallint` | Yes | Stored hierarchy depth and ordering. |
| `hilbert_order` | `smallint` | Yes | Position in the Hilbert-ordered grid. |
| `hilbert_base64` | `varchar(1)` | Yes | Compact grid-position metadata. |
| `hexagram` | `nvarchar(1)` | Yes | Symbol used in category-grid display. |

The hierarchy is rooted at category `151885` (Concept) in the inspected
database. The 64 populated gameplay nodes appear across the tree, and three
additional intermediate nodes had stored `h_count` zero. Grid order and tree
order serve different presentation needs.

[`spViewHierarchy`](../sql/spCreateHierarchy.sql) recomputes `h_count` and
updates `depth` and `place` for populated nodes. Despite its name, it modifies
the database. Stored hierarchy metadata can drift from current item
assignments; it is not automatically maintained by every item change.

## `wiki.title`

This is a wide, denormalized snapshot of items and their article titles:

- `wikidata` is the primary key and represents an item Q-ID.
- `lang_count` and `hypernym` are copied from `wiki.item`.
- Each additional column is a language code, containing that item's title
  in that language or `NULL`.

The inspected table has 325 columns: three item metadata columns and 322
language columns. [`spCreateTableTitle`](../sql/spCreateTableTitle.sql) drops
and recreates the table, then populates language columns. It is a destructive
refresh operation, not a read-only query.

The web application's query layer reads `wiki.item` and `wiki.article`
directly. The wide table is not automatically synchronized with them and
should be treated as a snapshot unless its refresh state is established.

## Question selection and session state

The backend's exact-mode query filters `wiki.item` by ladder range, selected
category IDs, and previously correct answers, then joins article rows for the
question language, English, and answer language. Fuzzy-mode queries use
different join requirements and can obtain additional descriptions or related
answers from live Wikidata requests in the browser.

An empty list of positive category IDs results in no category predicate in
the current SQL construction; it does not mean “match no categories.”
Previous correct item IDs are excluded by the current question-selection
queries, while incorrect ones can recur.

The current game board is exchanged with the browser as JSON rather than
stored in a `wiki` session table. The board maps ladder levels to lists of
signed item IDs: positive for correct answers and negative for incorrect
answers. Browser session history and preference cookies are separate from the
SQL data model. See [`quiz.py`](../src/quiz.py) and
[`app.js`](../src/app.js).

## Indexes and integrity

The inspected database includes:

- Clustered primary keys on `item.id`, `article(item, language)`,
  `category.item`, and `title.wikidata`.
- A unique index on `language.code`.
- Indexes supporting item language-count/category lookups and article
  language/Soundex lookups.
- Foreign keys from `item.hypernym` to `item.id` and from
  `category.hypernym` to `category.item`.

These constraints do not enforce every logical relationship shown above.
Integrity checks should therefore distinguish missing references from
intentionally nullable or independently refreshed metadata.

## Observed local snapshot

| Observation | Result |
| --- | ---: |
| Items | 48,007 |
| Article rows | 1,781,321 |
| Language rows | 322 |
| Category rows | 67 |
| Wide title rows | 47,931 |
| Items with no assigned hypernym | 4,305 |
| Assigned items whose hypernym is absent from `wiki.category` | 11 |
| Articles whose item is absent from `wiki.item` | 0 |
| Articles whose language code is absent from `wiki.language` | 3,838 |
| Items whose stored `lang_count` differs from their article-row count | 4 |
| Category rows whose stored `h_count` differs from current assignment count | 61 |
| Items absent from `wiki.title` | 80 |
| Title rows absent from `wiki.item` | 4 |
| Matched title/item rows with a differing `lang_count` or `hypernym` | 4,202 |

The unregistered article language codes include `bew`, `anp`, and `kge`.
Their presence is an observation, not by itself a determination that those
article rows should be deleted or language rows added.

## Read-only inspection examples

Run these as separate `SELECT` statements against an authorized development
database. They do not invoke maintenance procedures:

```sql
-- Inspect an item and its category.
SELECT i.id, i.lang_count, i.hypernym, c.title AS category_title
FROM wiki.item AS i
LEFT JOIN wiki.category AS c ON c.item = i.hypernym
WHERE i.id = 283;

-- Inspect its available article titles.
SELECT language, title, title_latin, soundexo, soundexr
FROM wiki.article
WHERE item = 283
ORDER BY language;

-- Compare stored category counts with current direct assignments.
SELECT c.item, c.title, c.h_count AS stored_count,
       COUNT(i.id) AS current_count
FROM wiki.category AS c
LEFT JOIN wiki.item AS i ON i.hypernym = c.item
GROUP BY c.item, c.title, c.h_count
ORDER BY c.item;
```

Before any refresh or repair, decide which dataset is authoritative, back up
the target database, and review the procedure and its effects. In particular,
the hierarchy and ranking procedures update stored metadata, and the wide
title-table procedure drops and rebuilds a table.
