# Knowledge-base design proposals

Status: design discussion; the shared-content direction below is agreed but not implemented, and the remaining proposals are open.
The current graph can store notes, JSON properties, typed links, and whole-message annotations.
These proposals concern a potential knowledge-base frontend and its underlying graph model.

## Shared content for custom types

Currently, `notes` provides a title and body only for nodes of the built-in note type.
Custom types can store properties in JSON, but cannot also use the `notes` extension row.

Shared content should be a general capability, decoupled from the `note` type, so a project, person, or book can use the same content model.
The `note` type remains a general-purpose node type.
Use-case-specific node types may have their own optimized extension tables, independent of shared content.

The shared content contract remains open: decide which entities can have content, whether it is optional, and whether a node can have more than one body.
Also decide how titles and type-specific properties relate to shared content.

### Imported message content

Messages may benefit from the same content model, including shared search and annotation behavior, but moving their text into shared content is not yet decided.
Imported message content is source-owned and currently treated as immutable by the importer, while note and custom-entity content may be user-editable.
Any shared model must preserve that distinction and allow messages without text.
Before deciding whether messages should reuse shared content, define the editing rules and whether the model can represent non-text message parts.

## Links in text and graph edges

The schema stores note bodies and graph edges separately.
A link written in a body does not automatically create or update an edge.

Decide whether text links such as `[[Note name]]` create edges automatically, and whether the text or the graph is the source of truth.
Define how links are resolved, how duplicates and missing targets are handled, and what happens when links or target titles change.

## Hierarchy and ordering

Typed edges can represent parent-child relationships, but do not by themselves enforce a tree, prevent cycles, or provide sibling ordering.

Decide whether the knowledge base needs folders, outlines, blocks, or other nested content.
For each hierarchy, define whether nodes can have multiple parents, whether cycles are forbidden, and how siblings are ordered.
Distinguish structural relationships from ordinary graph links before choosing constraints.

## Property validation and schema evolution

Node and edge types can carry JSON Schema metadata, but the current SQL does not validate properties against it.

Decide whether property schemas are advisory or enforced by the application, and when validation occurs.
Define how existing nodes and edges are handled when a type's property definition changes, including invalid existing data and any migration or versioning policy.

## Passage-level annotations

The existing `annotates` edge can connect a note to a whole message; it does not identify a passage.

If highlights or passage-level notes are needed, define how an annotation identifies a range in the message and how it is displayed.
Decide what happens if the source text changes, a range cannot be resolved, or a message is removed.
