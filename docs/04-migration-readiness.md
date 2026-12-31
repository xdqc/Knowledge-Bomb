# PostgreSQL migration

The local `wiki_20250831.bacpac` snapshot has been imported into PostgreSQL 19.
The [development guide](02-development.md) describes how to select the
PostgreSQL application adapter. This is a **best-effort port**, not a
certification of SQL Server behavioral equivalence or production readiness.
See the [data model](03-data-model.md) for the original schema and its drift.

## Import and verify

[`migrate_bacpac.py`](../scripts/migrate_bacpac.py) supports the five tables
and BCP column types in this backup, not arbitrary BACPAC files. It imports the
table data, primary/unique/foreign keys and supporting PostgreSQL indexes.
It does not migrate SQL Server logins, users, permissions, or index options.
It preserves the existing `wiki.title` snapshot rather than refreshing it.

Create a **new, empty** destination database using an authorized account, and
configure libpq authentication separately (for example via `.pgpass`). From
the repository root, an example is:

```sh
export PGHOST=localhost PGPORT=5432 PGUSER=wiki_rw PGDATABASE=wiki
createdb -T template0 -E UTF8 wiki
python3 scripts/migrate_bacpac.py .tools/wiki_20250831.bacpac --load
psql -v ON_ERROR_STOP=1 -1 -f sql/postgres-routines.sql
python3 scripts/migrate_bacpac.py .tools/wiki_20250831.bacpac --verify
```

`createdb` fails if the database already exists. The importer creates the
`wiki` schema transactionally and fails if that schema exists; it does not
drop an existing database or schema. Use `--psql /path/to/psql` if `psql` is
not on `PATH`. Running the importer without `--load` or `--verify` only
checks the backup. The routine script installs functions separately.

The load and verify modes calculate an order-independent SHA-256 sum and XOR
of each encoded row and compare the results and row counts with PostgreSQL
`COPY` output. This detects differences with high probability, but is not a
substitute for independently validating the BCP decoder against SQL Server.
Verification runs after the import commits; a failure leaves the database in
place for investigation. Use a quiescent database for reliable results.

The local import verified all rows in all five tables, and all 15 metrics in
the local aggregate baseline matched. The five browser tests passed against
PostgreSQL. The local baseline is an ignored snapshot, not a reusable
collector: [`migration_baseline.py`](../scripts/migration_baseline.py) and
its corresponding test file are currently empty.

## Routine and query differences

[`postgres-routines.sql`](../sql/postgres-routines.sql) ports the backup's
three scalar functions and four procedures as PostgreSQL functions. Call them
with `SELECT`, not `EXEC` or `CALL`. In particular:

- `wiki.spcreatetabletitle()` **drops and rebuilds** `wiki.title`.
- `wiki.spviewhierarchy()` updates category counts, ordering, and Hilbert
  metadata; `wiki.spviewlanguageranking()` updates language ranks.
- `wiki.spviewitemsonladder()` returns the ladder from the BACPAC; some
  ranges differ from the checked-in SQL Server procedure and game ladder.
- `dbo.removepattern()` supports the two patterns used by the hierarchy
  routine, not arbitrary SQL Server `PATINDEX` patterns; others raise an error.

Review these functions before running them. They are best-effort equivalents:
PostgreSQL collation, Unicode length rules, ordering, formatting, and routine
result semantics can differ. The PostgreSQL question adapter uses each
answer's **stored** Soundex codes for distractors instead of recalculating
SQL Server Soundex. It ensures the correct title is included, but exact
distractor distribution and SQL Server parity remain unverified. The
data-maintenance script still targets SQL Server.

## Migration gates

1. **Agree on scope and semantics.** Identify the authoritative source,
   destination, migration owner, downtime or dual-run needs, and expected
   dataset version. Decide whether to retain, rebuild, or retire the stale
   `wiki.title` snapshot. Record approved differences rather than silently
   treating them as errors or fixing them during migration.
2. **Preserve and restore.** Before any changes, create and verify a restorable
   source backup using the environment's approved procedure. Rehearse restore
   and rollback separately from the live system. Keep source data unchanged
   until acceptance and cutover decisions are made.
3. **Establish a consistent baseline.** Capture the aggregate report on a
   stable source and run the existing browser suite. Record application and
   schema versions, source identity, capture method, time, known drift, and
   external-service dependencies. Never put credentials in the report.
4. **Specify a portable data contract.** Define keys, nulls, character
   encoding, date/time semantics, Q-ID representation, language codes, category
   hierarchy, ordering, and the treatment of cached fields. Preserve existing
   anomalies unless a separately approved transformation addresses them.
   Document provenance, source version, reuse terms, and licensing before
   distributing data; do not assume the application license covers the data.
5. **Rehearse into an isolated destination.** Add a destination-specific
   collector that produces the same version-1 metric names and definitions
   before using `compare`. Account explicitly for collation, case and accent
   sensitivity, Unicode, null handling, and any approved schema differences.
   In particular, if `wiki.title` is intentionally omitted, its metrics
   cannot simply be compared as though the table were retained.
6. **Verify data and behavior.** Aggregate counts alone are insufficient:
   perform keyed, full-row reconciliation with an agreed canonical encoding,
   including Unicode, nulls, dates, and duplicate handling. Test joins and
   filters, language ordering, category hierarchy, ladder boundaries, scores,
   random selection, and Soundex/distractor behavior. Re-run the end-to-end
   suite on the same controlled dataset; its live network dependencies mean it
   is not a deterministic substitute for lower-level contract tests.
7. **Approve cutover or rollback.** Review differences and test results, confirm
   backup restoration and rollback steps, and record an explicit acceptance
   decision. Do not delete the source or run maintenance procedures as part of
   the readiness checks.

The application now uses PostgreSQL only. Full equivalence, a reproducible
data-refresh pipeline, and a production cutover decision remain future work.

## Soundex portability

Soundex is not specific to SQL Server. PostgreSQL provides `soundex` through
its [`fuzzystrmatch` extension](https://www.postgresql.org/docs/current/fuzzystrmatch.html),
but matching results across engines is not guaranteed. SQL Server's
[`SOUNDEX`](https://learn.microsoft.com/en-us/sql/t-sql/functions/soundex-transact-sql)
is collation-sensitive and depends on its database compatibility level.
PostgreSQL cautions that its Soundex implementation does not work well with
UTF-8 multibyte text or non-English names.

The current ingestion code calculates `wiki.article.soundexo` from
`title_latin` and `soundexr` from its reverse. The former SQL Server adapter
recalculated Soundex at query time; the PostgreSQL adapter uses the answer's stored
codes. Preserving the columns alone does not guarantee equivalent behavior.

Before switching engines:

- Preserve the original `title_latin`, `soundexo`, and `soundexr` values.
  Record the source SQL Server collation and compatibility level.
- Compare SQL Server and destination results for the same title inputs and
  their reverses, including empty strings, punctuation, and non-ASCII text.
  Separately compare the source's stored codes with its freshly computed codes
  so pre-existing differences are not mistaken for migration differences.
- Check the resulting distractor selections and fallback behavior, not just
  individual codes. If results differ, either implement and validate a
  compatible calculation or explicitly approve a behavior change and a
  consistent strategy for both stored and query-time codes.

These Soundex comparisons are not yet automated.
