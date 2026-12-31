# Database migration readiness

This is an engine-neutral preparation plan, not a decision to migrate or a
target-database design. The existing application continues to use SQL Server.
See the [data model](03-data-model.md) for the observed schema and its known
drift, and the [development guide](02-development.md) for setup and browser
tests.

## What is available

- The browser suite exercises the application against its current database,
  CDN dependencies, and live Wikidata.
- [`migration_baseline.py`](../scripts/migration_baseline.py) collects
  aggregate SQL Server counts and integrity observations without exporting
  individual rows. Its queries are `SELECT` statements; use an authorized
  read-only account because the script does not restrict account permissions.
- The same script compares two version-1 JSON reports. It does not yet collect
  metrics from another database engine.

### Capture and compare

Run these commands from the repository root with the Python dependencies and
`SQL_READ` configured as described in the development guide:

```powershell
New-Item -ItemType Directory -Force .tools | Out-Null
python .\scripts\migration_baseline.py capture --output .\.tools\baseline-before.json
python .\scripts\migration_baseline.py capture --output .\.tools\baseline-after.json
python .\scripts\migration_baseline.py compare .\.tools\baseline-before.json .\.tools\baseline-after.json
python -m unittest discover -s tests -p test_migration_baseline.py -v
```

Capture writes a new UTF-8 file and refuses to overwrite an existing one.
Omit `--output` to print the report to standard output. `.tools` is ignored
by Git. Reports include the database name, collation, capture time, and
aggregate counts, but not the connection string or individual data rows.
Handle reports according to the sensitivity of the source environment.

Compare prints `{}` and exits with status zero when all metrics match. It
prints changed counts and exits nonzero when they differ; malformed or
incompatible reports also fail. Capture metadata is not compared. The metrics
and their exact SQL definitions are in the script. Version 1 covers:

- Row counts for the five observed `wiki` tables.
- Missing category, item, language, and wide-title references; unassigned
  item categories; and discrepancies in stored language and category counts.
- Wide-title metadata discrepancies and duplicate article-key or language-code
  groups. Duplicate metrics count groups, not excess rows.

These are **observations, not validity thresholds**: known nonzero counts
exist in the source. A difference needs investigation rather than automatic
repair. Counts can match even when individual rows or behaviors differ.

Each metric is a separate query under the connection's default isolation level.
The report is **not a guaranteed point-in-time snapshot** if the database
changes during capture. Capture against a quiescent, authorized copy or arrange
an appropriate consistent snapshot before treating the report as a migration
gate. Record how consistency was established alongside the report.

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

The current query layer uses SQL Server-specific syntax and behavior, and the
checked-in SQL does not fully bootstrap the observed database. A destination
adapter, schema migrations, and a reproducible dataset are future work; this
baseline does not implement or certify them.
