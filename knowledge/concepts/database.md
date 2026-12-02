---
type: Architecture
title: Shared Database
description: SQLite schema baseline and persistence entry points for the application.
status: draft
---
# Shared database

SQLite schema version 1 adds the brief_revision table and backfills confirmed briefs from existing research snapshots in one transaction.

| Record | Identity and access |
| --- | --- |
| Research session | `research.id`. Use `ResearchStore.list()` for summaries and `ResearchStore.get(id)` for the session and its write revision. |
| Confirmed brief revision | `(research_id, number)`, with a stable confirmation event ID. Use `ResearchStore.list_brief_revisions(id)` for the ordered confirmation events and their recorded briefs. |

The write revision detects concurrent changes to the entire session. The brief revision number advances only on confirmation or a changed confirmed brief. The store writes the snapshot and its brief revisions in one transaction. Developers should use `PUT /api/research/{id}/brief` for the application confirmation flow and load the complete state with `GET /api/research/{id}`. Internally, Python applies the change before the store persists it.
