# RelGraphDB agent guidance

This repository contains an experimental PostgreSQL property-graph schema with chat snapshot import.
`schema/schema.sql` is the current source of truth; there is no application, importer, or migration framework yet.
The regression suite is in `tests/test_schema.py`; it currently drops a fixed database named `schema_test`, so do not run it on a server with data under that name.

## Working on the schema

- Read the affected tables, functions, and callers together before changing behavior.
- Preserve the shared node ID space, typed endpoint constraints, and the distinction between structural foreign keys and graph edges unless a change explicitly revisits the design.
- Treat branches as derived data with unstable IDs; durable references belong on nodes.
- JSON Schema metadata is not validated by this SQL; do not assume application validation exists.
- Import staging tables are shared and snapshots are expected to be complete for one source; assess concurrent imports and deletion behavior before changing the workflow.
- Keep prototype assumptions distinct from guarantees, especially around snapshot reconciliation and message tree integrity.
- Do not use real chat exports or personal data in tests or commit them to the repository.

## Verification

- Test SQL changes against a disposable PostgreSQL database, targeting PostgreSQL 18 or higher unless requirements change.
- Exercise constraints, failure cases, repeat imports, deletion, and branching as relevant to the change.
- Run scripts with `psql -v ON_ERROR_STOP=1` so SQL errors stop execution.
- Report when PostgreSQL or a suitable test database is unavailable; do not claim unrun tests passed.
