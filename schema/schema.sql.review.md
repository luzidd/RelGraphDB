---
reviewed_file: schema.sql
sha256: 9c39bf0a3f59818a404d8575fbaef8795db3de5013721a8eb142d486b5be9173
scope: Static review of schema changes, staging digest, and regression tests
verification: PostgreSQL execution and regression tests were not performed; PostgreSQL tools and psycopg were unavailable in the review environment
---

# Review of `schema.sql`

The hash identifies the exact reviewed version of [`schema.sql`](schema.sql).
Reassess line references and findings when the files change.
Claude reported passing tests and benchmarks; those results were not independently verified here.

## Findings

### Source-dependent assumption: timestamps identify conversations with new messages

[`schema.sql:702`](schema.sql#L702), [`schema.sql:728`](schema.sql#L728)

New messages are imported only for conversations selected into `changed`.
If a source can add messages without advancing a conversation's non-null timestamp, those messages can be skipped.
The import now reports the count of conversations excluded from new-message discovery, but cannot establish whether those conversations contain new messages.
Verify this timestamp assumption for each source.

### Medium: Concurrency tests can pass when the worker never finishes

[`tests/test_schema.py:609`](../tests/test_schema.py#L609), [`tests/test_schema.py:611`](../tests/test_schema.py#L611)

After a timed join, an empty outcome is interpreted as the import being refused.
If the worker remains blocked or exits before recording an outcome, the test can pass without verifying rejection.
Fail explicitly if the worker is still alive or has not reported a result, and check the expected rejection reason.

## Verification

The schema hash identifies this version, including the subsequent skipped-conversation count change.
PostgreSQL execution and the regression suite were not run.
