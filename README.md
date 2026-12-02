# RelGraphDB

RelGraphDB is an experimental PostgreSQL schema for storing a heterogeneous knowledge graph alongside branching AI chat conversations.
It combines relational constraints for structure with JSONB properties for types defined at runtime.
The repository currently contains a SQL prototype, not a complete application or export parser.

## Graph model

- **Nodes:** Every entity has a row in `nodes` and a registered type.
  Built-in types include people, notes, conversations, and messages; user-defined types can store flexible JSONB properties.
  Notes, conversations, and messages also have extension tables with typed columns.
- **Edges:** Relationships have registered types and permitted endpoint type combinations.
  Foreign keys enforce endpoint types, and partial unique indexes enforce single-edge rules.
  Use `add_edge()` to fill in the type information required by those constraints.
- **Chat branches:** Messages form a parent-linked tree for edits and regenerations.
  `branches` and `branch_messages` are derived paths through that tree.
  Branch IDs change on rebuild, so attach lasting notes and relationships to messages or conversations instead.

Type registries can store JSON Schema documents, but the prototype does not validate JSON properties against them.

## Snapshot imports

The schema provides staging tables and `import_snapshot()` for complete snapshots from a chat source.
The import matches conversations and messages by source IDs, creates graph nodes, records authorship, reconciles source deletions, and rebuilds affected branches.
See the SQL comments for the staging workflow; preparing exports and creating person nodes are outside this repository.

The result includes `skipped_conversations`: conversations excluded from new-message discovery because their timestamps were not newer.
A skipped conversation may still contain new messages; the import did not check.

**Prototype limitation:** Import reconciliation, tree integrity, deletion behavior, and concurrent use have not been independently validated here.
Use disposable data until those behaviors are tested and reviewed.

## Try the schema

The SQL states that it was tested on PostgreSQL 16.
Run it only against a new, disposable database: it creates tables and functions in the current schema and is not an idempotent migration.

```sh
createdb relgraphdb_dev
psql -v ON_ERROR_STOP=1 -d relgraphdb_dev -f schema/schema.sql
```

## Tests and design notes

The regression suite is in `tests/test_schema.py` and uses `staging_digest.py`.
It creates and drops disposable databases and requires PostgreSQL, psycopg 3, and database creation privileges.

Open design directions for a knowledge-base frontend are recorded in [knowledge-base design proposals](docs/knowledge-base-proposals.md).
