---
reviewed_file: schema.sql
sha256: 336325f1d16a7f5be8ef717991ee14d32693379d30da83867b87956230d6a487
scope: Static review of schema changes, staging manifest, and regression tests
verification: PostgreSQL execution and regression tests were not performed; PostgreSQL tools and psycopg were unavailable in the review environment
---

# Review of `schema.sql`

The hash identifies the exact reviewed version of [`schema.sql`](schema.sql).
Reassess line references and findings when the files change.
Claude reported passing tests and benchmarks; those results were not independently verified here.

## Findings

### High: Test suite can destroy an existing database

[`tests/test_schema.py:21`](../tests/test_schema.py#L21), [`tests/test_schema.py:34`](../tests/test_schema.py#L34)

The suite uses the fixed database name `schema_test`, terminates its connections, and drops it without confirmation.
Running the suite on a server with an unrelated database of that name can destroy its contents.
Create a uniquely named disposable database and drop only the database created by that test run.

### High: Branches can still include deleted messages

[`schema.sql:341`](schema.sql#L341)

Leaf selection excludes deleted messages, but the recursive walk includes every ancestor.
If a middle message is deleted while its child remains present, the deleted message still appears in the branch.
Define how a live descendant connects across a deleted ancestor, implement that policy in the walk, and test this case.

### High: Additive imports can overwrite existing conversation state

[`schema.sql:694`](schema.sql#L694), [`schema.sql:762`](schema.sql#L762)

Additive mode skips deletion and restoration, but still updates titles, timestamps, and active leaves before checking `reconcile`.
With a missing stored timestamp, an older unordered export can replace current conversation state.
Restrict unordered imports to inserts, or define and enforce a safe update policy.

### Medium: The manifest conflates NULL and empty text

[`schema.sql:518`](schema.sql#L518), [`staging_manifest.py:30`](../staging_manifest.py#L30)

A `NULL` title and an empty title produce the same digest; the same applies to message content.
The title collision was confirmed in the Python implementation.
Encode nullness explicitly in both implementations and add cross-language tests.

## Verification

The schema hash matches the reported hash.
Python syntax checks and `git diff --check` passed.
The PostgreSQL suite was not run; its fixed database name is destructive on a shared server.
