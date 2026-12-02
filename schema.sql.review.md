---
reviewed_file: schema.sql
sha256: c775dccaa945b694a11cd8647610458bc20b259ada07c8f6b0d5d2a576be2215
scope: Static review of changes to the PostgreSQL graph schema and snapshot import
verification: PostgreSQL execution and regression tests were not performed; PostgreSQL tools were unavailable in the review environment
---

# Review of `schema.sql`

The hash identifies the exact reviewed version of [`schema.sql`](schema.sql).
Reassess line references and findings when the file changes.
Claude reported passing tests and benchmarks for an earlier set of findings; those results were not independently verified here.

## Findings

### High: Conversation deletion accepts unrelated node IDs

[`schema.sql:387`](schema.sql#L387), [`schema.sql:391`](schema.sql#L391)

`delete_conversation()` deletes the node matching its argument without first checking that it is a conversation.
Passing a person or note ID deletes that node and cascades to its edges.
Validate that the argument identifies an existing conversation before deleting any nodes, and reject other IDs.

### High: Staging locks do not prove a fresh snapshot was loaded

[`schema.sql:468`](schema.sql#L468), [`schema.sql:475`](schema.sql#L475)

The guard checks for exclusive locks and a nonempty conversation staging table, but neither proves that both staging tables were truncated and loaded with a complete snapshot in the current transaction.
A caller can acquire the locks while leaving stale or incomplete data in staging, causing reconciliation to mark records missing or restore incorrect records.
Encapsulate staging and import in a controlled workflow that establishes snapshot identity and completeness; retain the locks to serialize concurrent imports.

### High: Orphan staged messages can restore absent records

[`schema.sql:607`](schema.sql#L607)

The message restoration query does not require the message's conversation to occur in `stage_conversations`.
If `stage_messages` contains a row for a conversation absent from the snapshot, a previously deleted message in that conversation can be restored despite the conversation being absent.
Validate that staged messages belong to staged conversations before reconciliation, and restrict restoration to conversations present in the snapshot.

### Medium: Branches are rebuilt when no messages were added

[`schema.sql:617`](schema.sql#L617)

The import rebuilds branches for every conversation in `changed`, including conversations whose timestamp advanced without any new messages.
This contradicts the documented behavior and unnecessarily changes derived branch IDs.
Rebuild only conversations whose message tree or active-branch state requires it.
