# Knowledge-base design proposals

Status: proposals for discussion; none of these decisions has been made or implemented.
The current graph can store notes, JSON properties, typed links, and whole-message annotations.
These proposals concern a potential knowledge-base frontend and its underlying graph model.

## Shared content for custom types

Currently, `notes` provides a title and body only for nodes of the built-in note type.
Custom types can store properties in JSON, but cannot also use the `notes` extension row.

Consider separating editable content from graph type so that a project, person, or book can have the same title and body editing experience as a note.
Decide which entities can have content, whether content is optional, and how shared content relates to type-specific properties.
This is the recommended first decision because it affects the editor and other features.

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
