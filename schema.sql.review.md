---
reviewed_file: schema.sql
sha256: 0ed4e3e877e6f830b596d6b03fb787ee26d8dc06d3315b40b67a718326ababb6
scope: Static review of changes to the PostgreSQL graph schema and snapshot import
verification: PostgreSQL execution and regression tests were not performed; PostgreSQL tools were unavailable in the review environment
---

# Review of `schema.sql`

The hash identifies the exact reviewed version of [`schema.sql`](schema.sql).
Reassess line references and findings when the file changes.
Claude reported passing tests and benchmarks; those results were not independently verified here.

## Findings

### High: Older snapshots can bypass the ordering guard

[`schema.sql:483`](schema.sql#L483), [`schema.sql:497`](schema.sql#L497)

The snapshot timestamp is optional, so an older export submitted without a timestamp passes the ordering check.
Reconciling that export can soft-delete conversations created since it was captured.
Require a trustworthy ordering value for destructive reconciliation, or require explicit authorization when ordering is unknown.

### High: Row counts do not establish snapshot identity or completeness

[`schema.sql:446`](schema.sql#L446), [`schema.sql:547`](schema.sql#L547)

The import records a file hash but does not compare it with the loaded data.
For example, loading a different export with the same conversation and message counts passes the guard and can reconcile against the wrong snapshot.
Bind staged data to a verified manifest or digest, and document which completeness guarantees depend on the caller.

### Medium: Concurrent ordering depends on transaction isolation

[`schema.sql:493`](schema.sql#L493)

Under `REPEATABLE READ`, an import transaction can establish its snapshot before waiting for another import's staging lock.
Its subsequent lookup may not see the import that just finished, allowing the ordering check to use stale history.
Enforce a supported isolation level or use an ordering mechanism that detects concurrent changes, and test waiting imports at each supported isolation level.

## Known limitation

Soft-deleted messages remain in the tree.
If the export's active message has a soft-deleted child, the active message is not a leaf and no branch is marked active.
