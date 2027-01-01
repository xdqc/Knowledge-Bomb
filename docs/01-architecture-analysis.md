# Architecture analysis

Knowledge Bomb is a multilingual knowledge-exploration system expressed as a
quiz. It combines a curated Wikipedia/Wikidata corpus, a gameplay-oriented
classification, adaptive question selection, and a visual knowledge profile.

This document describes the original SQL Server architecture and its trade-offs.
The application now uses a best-effort PostgreSQL adapter; see the
[migration guide](04-migration-readiness.md). Database
figures are observations from the local SQL Server database on 2026-12-31, not
guarantees about production or future snapshots.

## 1. Categorical: how knowledge is grouped

The game organizes its content along several dimensions:

| Dimension | Representation | Role |
| --- | --- | --- |
| Subject | Hypernym category | Filters questions and groups knowledge-profile results. |
| Language | Question and answer languages | Determines how an item is presented. |
| Rarity | Number of Wikipedia language versions | Determines eligibility for difficulty-ladder bands. |
| Choice difficulty | Number of answer choices | Controls the number of possible answers. |
| Mode | Title, description, or related concept | Changes the kind of association being tested. |
| Performance | Correct and incorrect answers | Drives progression, scoring, and visual feedback. |

The 64 populated gameplay categories are nodes distributed throughout a
hierarchy, not 64 independent top-level subjects. In the inspected database,
`wiki.category` contains 67 rows: 64 with populated category counts and three
intermediate nodes with no directly assigned items.

These dimensions allow the same corpus to support exploration, language
practice, and subject-specific play. The trade-off is that each item has one
stored gameplay category, even though a concept may reasonably belong to
multiple subjects.

See the [hypernym hierarchy](../docs/hypernym-hierarchy.md) and
[language-picker design](../docs/languages-cluster.md).

## 2. Ontological: what the system represents

The core entity is a Wikidata item, identified by its numeric Q-ID. Wikipedia
article titles in different languages are linked representations of that item:

```text
Wikidata item
  |-- Wikipedia titles in different languages
  |-- one assigned gameplay category, when available
  `-- language-version count
```

The category tree is a gameplay-oriented projection of a richer semantic graph.
Wikidata permits multiple relationships and parents; the game stores a single
category assignment for an item. The project's stated priority is gameplay
first, performance second, and academic precision last.

Consequently:

- Titles for the same item are articles about the same subject, not necessarily
  exact word-for-word translations.
- A fuzzy-mode answer is a related concept, not necessarily an equivalent one.
- The knowledge-profile grid reflects this particular classification, not an
  objective or exhaustive map of knowledge.

The single-category model makes filtering and visualization straightforward.
If additional relationships become useful, they can be considered separately
from the existing gameplay category rather than assumed to be interchangeable
with it.

See the [project description](../README.md#hypernym-hierarchy) and
[database queries](../src/query.py).

## 3. Epistemological: what can be inferred

The system's metrics are useful within their intended context, but they are
proxies rather than direct measures of all the concepts they suggest:

- **Language count** indicates how widely an item appears across Wikipedia
  language editions. It is not a direct measure of conceptual difficulty,
  importance, or universal relevance.
- **Answer correctness** reflects performance on the sampled questions, selected
  languages, mode, and distractors. It does not by itself establish general
  knowledge.
- **The knowledge profile** visualizes observed answers by category. Uneven
  sampling or small numbers of answers can affect the apparent result.
- **Language ranking** measures coverage of the curated corpus using weighted
  language counts, not the overall quality or completeness of a Wikipedia
  edition.

There is a methodology detail worth reconciling: the
[ranking documentation](../docs/languages-ranking.md) describes coverage as a
ratio of weighted sum model (WSM) values. The
[ranking procedure](../sql/spViewLanguageRanking.sql) instead divides the
underlying squared sums, and its English denominator includes items below the
20-language threshold used for the per-language numerator.

Scores and profiles should therefore be described as game indicators with
documented assumptions and limitations. Stronger measurement claims would
require separate validation.

## 4. Structural: how components fit together

```text
Wikipedia / Wikidata
       |
       |-- ingestion and curation scripts
       v
SQL Server: items, articles, languages, categories
       |
       v
Flask API: selection, progression, scoring
       |
       v
Vue browser client: game, language map, profile
       |
       `-- live Wikidata and Wikiquote requests
```

The principal components are:

- [`src/query.py`](../src/query.py): SQL access and query construction.
- [`src/quiz.py`](../src/quiz.py): quiz rules, progression, and scoring.
- [`src/serve.py`](../src/serve.py): Flask endpoints and rate limits.
- [`src/app.js`](../src/app.js): readable browser application code.
- [`www/app.js`](../www/app.js): browser application script loaded by
  [`www/index.html`](../www/index.html).
- [`data/popwiki.py`](../data/popwiki.py): data collection and maintenance.
- [`sql/`](../sql/): SQL procedures and data-analysis scripts.

The database contains:

| Table | Role | Local snapshot rows |
| --- | --- | ---: |
| `wiki.item` | Wikidata items, language counts, and category assignments | 48,007 |
| `wiki.article` | Per-item, per-language titles and matching fields | 1,781,321 |
| `wiki.language` | Language metadata, labels, ranks, and map coordinates | 322 |
| `wiki.category` | Category hierarchy and presentation metadata | 67 |
| `wiki.title` | Wide, denormalized item/title table | 47,931 |

`wiki.article.item` and `wiki.title.wikidata` logically refer to
`wiki.item.id`. The inspected database does not enforce those two relationships
with foreign keys. Its `item.hypernym` foreign key points to `item.id`, while
`category.hypernym` points to `category.item`. The application also joins item
hypernyms to category items.

The architecture combines a curated local dataset with live Wikidata
enrichment. Its coupling and maintenance considerations include:

- The query module opens a database connection when imported.
- Game behavior is distributed across the database, backend, and browser.
- The readable and served JavaScript are separate files; no build process for
  synchronizing them is documented in the repository.
- The checked-in SQL does not fully recreate the inspected database.
- The browser sends the board and answer correctness to the backend for
  progression. Scores are game results, not tamper-resistant assessments.

## 5. Methodological: how results are produced

The main workflow is:

1. Curate Wikipedia/Wikidata items and assign gameplay categories.
2. Select a ladder band based on item language count.
3. Filter items by selected languages and categories.
4. Choose an item and generate answer choices.
5. Record the answer and probabilistically adjust the ladder level.
6. Calculate a score and visualize category performance.

The 32 ladder bands in [`src/quiz.py`](../src/quiz.py) overlap; an item can be
eligible at multiple levels. Ladder level and number of choices are separate
aspects of difficulty.

Exact-mode distractors use transliterated titles and Soundex-style similarity,
with a fallback. Description and fuzzy modes can also depend on live Wikidata
queries. If the browser cannot obtain a suitable description or related answer,
it may request another question.

The scoring function uses hard-coded item counts for its ladder bands. Those
counts differ from the inspected database:

| Ladder level | Language-count range | Count in code | Local matching items |
| --- | --- | ---: | ---: |
| 1 | 95 inclusive to 320 exclusive | 1,406 | 1,731 |
| 32 | 4 inclusive to 20 exclusive | 2,308 | 4,845 |

These local counts include all items in the range, before language and category
filters. Because the hard-coded values participate in scoring, recalibration is
a game-design change as well as a data-maintenance task. Tests and a decision
about historical score comparability should precede such a change.

## 6. Chronological: how the architecture evolved

Git history shows an incremental evolution:

- **2021:** Initial Wikidata/SPARQL and SQL work, hypernym classification,
  language ranking, difficulty ladder, language picker, and quiz UI.
- **Late 2021 to early 2022:** Fuzzy matching, description mode, live Wikidata
  relationships, and the 8-by-8 Hilbert category grid.
- **2024:** Azure App Service deployment workflow updates.
- **2025:** Further data-maintenance and hypernym batch work.

In the inspected local database, item update timestamps span May 2021 through
August 2025. This is the range of stored timestamps, not evidence that every
item or external source was refreshed at the same time.

Different generations of the design coexist. For example, the application
uses 32 ladder levels, while
[`spViewItemsOnLadder.sql`](../sql/spViewItemsOnLadder.sql) describes an older
30-level configuration.

## Local database consistency observations

These are snapshot observations, not instructions to modify the database:

- 43,702 items have a hypernym assignment; 4,305 do not.
- 43,157 items have at least 20 language versions.
- Eleven assigned items refer to a hypernym absent from `wiki.category`.
- No orphaned article rows or duplicate `(item, language)` keys were observed.
- Three items lack an English article.
- `wiki.title` differs from the current `wiki.item` data: 80 items have no
  corresponding title row, four title rows have no corresponding item, and
  4,202 matched rows differ in language count or hypernym.

The runtime query layer reads `wiki.item` and `wiki.article` directly. The
wide `wiki.title` table is generated by
[`spCreateTableTitle.sql`](../sql/spCreateTableTitle.sql) and should not be
assumed current without checking its refresh process.

## Recommended direction

1. Document the data model, setup, scoring methodology, and the meaning and
   limitations of categories and profiles.
2. Make maintenance operations safe and reproducible. In particular,
   [`data/popwiki.py`](../data/popwiki.py) contains module-level deletion logic
   and should be reviewed before importing or running it.
3. Add focused tests for current quiz progression, scoring, and API behavior
   before changing rules.
4. Reconcile database and code drift using read-only checks first. Decide
   explicitly whether to refresh, retain, or retire `wiki.title`, and whether
   ladder scoring should be versioned or recalibrated.
5. Improve reliability and maintainability, including SQL parameterization,
   connection lifecycle, frontend build documentation, and handling of external
   service failures.
