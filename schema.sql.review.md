---
reviewed_file: schema.sql
sha256: 93e281f6fffb4007550b1590ec44ebf2b9fc95fb045d470ba3716ee14a087420
scope: Static review of the PostgreSQL graph schema and snapshot import
verification: PostgreSQL execution and regression tests were not performed; psql was unavailable in the review environment
---

# Review of `schema.sql`

The hash identifies the exact reviewed version of [`schema.sql`](schema.sql).
Reassess line references and findings when the file changes.

## Findings

### High: Snapshot restoration fails

[`schema.sql:415`](schema.sql#L415), [`schema.sql:470`](schema.sql#L470)

A conversation that disappears and later returns with an unchanged timestamp is excluded from `changed`, so its deletion marker remains set.
Messages previously marked deleted are not restored when they reappear, even if their conversation is processed.
Reconcile snapshot presence separately from the timestamp-based change detection and clear deletion markers for records that return.

### High: Missing timestamps prevent updates

[`schema.sql:415`](schema.sql#L415)

If either timestamp is `NULL`, the comparison does not select an existing conversation, so subsequent snapshots can be skipped indefinitely.
Define an explicit null-timestamp policy and test repeated imports with missing timestamps.

### High: Message trees lack integrity constraints

[`schema.sql:223`](schema.sql#L223), [`schema.sql:304`](schema.sql#L304)

A message can reference a parent in another conversation, resulting in incorrect derived branches.
Parent cycles are also possible and can make recursive walks run indefinitely.
Enforce same-conversation parentage and reject cycles when creating or changing parent links.

### High: Conversation deletion can leave orphan graph nodes

[`schema.sql:222`](schema.sql#L222)

Deleting a conversation cascades to its message extension rows, but not to the corresponding `nodes` rows.
Those nodes and their graph edges can remain without their message data.
Design the deletion operation to remove message nodes as well, and test the resulting cascades.

### High: Shared staging makes concurrent imports unsafe

[`schema.sql:376`](schema.sql#L376), [`schema.sql:464`](schema.sql#L464)

The staging tables are shared across sessions, so overlapping staging and imports can overwrite or mix snapshots.
A mismatched or incomplete snapshot can cause records to be incorrectly marked missing.
Isolate staging per import or serialize the entire staging-and-import transaction.
