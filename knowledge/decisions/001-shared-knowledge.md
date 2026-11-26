---
type: Decision
title: D-001 Shared Project Knowledge
description: Established repository documentation and OKF conventions.
status: stable
sources:
  - id: okf
    resource: https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/SPEC.md
    title: Open Knowledge Format v0.3 specification
---
# D-001 · Shared project knowledge

**State** Accepted for kickoff on 2026-11-26.

The requested kickoff follows TMS by keeping shared project context in a repository-local knowledge bundle. Use English project documentation and adopt OKF v0.3 for bundle metadata, concepts, indexes, provenance, and the update log.[^okf]

README introduces the project. AGENTS guides assistants to the relevant notes. The [bundle index](../index.md) is the shared entry point. Store project planning and decisions in the bundle. The proposed application stores user research state in SQLite and passages in its evidence layer, as described in [architecture](../concepts/architecture.md).

[^okf]: Open Knowledge Format v0.3, sections 3–5 and 8–9.
