# RelGraphDB

RelGraphDB is an experimental PostgreSQL schema for storing a heterogeneous knowledge graph alongside branching AI chat conversations.
It combines relational constraints for structure with JSONB properties for types defined at runtime.
The repository currently contains a SQL prototype, not a complete application or export parser.

## The concept

Every entity has a row in `nodes` and a registered node type.
Built-in types include people, notes, conversations, and messages; user-defined types can store flexible properties in JSONB.
Notes, conversations, and messages also have extension tables with typed columns.

Relationships are rows in `edges`, governed by registered edge types and allowed endpoint type combinations.
Foreign keys enforce endpoint types, and partial unique indexes enforce the configured single-edge rule.
The `add_edge()` function fills in the redundant type information required by those constraints.
JSON Schema documents can be stored in the type registries, but this prototype does not validate JSON properties against them.

Messages form a parent-linked tree, representing edits and regenerations as branches.
`branches` and `branch_messages` are derived root-to-leaf paths, rebuilt from that tree.
Branch IDs change on rebuild, so attach lasting notes and relationships to messages or conversations instead.

## Snapshot imports

The schema provides staging tables and `import_snapshot()` for full snapshots from a chat source.
It matches conversations and messages by source IDs, creates new graph nodes, records authorship, marks missing records as deleted in the source, and rebuilds branches for changed conversations.
The SQL comments describe the intended staging workflow; preparing export data and creating the person nodes are outside this repository.
The import result reports `skipped_conversations`: these conversations were excluded from new-message discovery because their timestamps were not newer, so this count does not establish that they contain no new messages.

Import reconciliation, tree integrity, deletion behavior, and concurrent use have not been independently validated here.
Treat this as a prototype and use disposable data until those behaviors are tested and reviewed.

## Try the schema

The SQL states that it was tested on PostgreSQL 16.
Run it only against a new, disposable database: it creates tables and functions in the current schema and is not an idempotent migration.

```sh
createdb relgraphdb_dev
psql -v ON_ERROR_STOP=1 -d relgraphdb_dev -f schema/schema.sql
```

The regression suite is in `tests/test_schema.py` and uses `staging_digest.py`.
It creates and drops disposable databases and requires PostgreSQL, psycopg 3, and database creation privileges.
There is no application yet.
