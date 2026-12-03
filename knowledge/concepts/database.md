---
type: Architecture
title: Shared Database
description: SQLite schema baseline and persistence entry points for the application.
status: draft
---
# Shared database

SQLite schema version 2 adds `research_candidate` and `research_evidence` alongside `research` and the `brief_revision` table introduced in version 1. Startup upgrades unversioned and version 1 databases in a single transaction. The migration backfills records from the original snapshots and reuses their IDs. The snapshot continues to carry the full research session for the existing API.

| Record | Identity and access |
| --- | --- |
| Research session | `research.id`. Use `ResearchStore.list()` for summaries and `ResearchStore.get(id)` for the session and its write revision. |
| Confirmed brief revision | `(research_id, number)`, with a stable confirmation event ID. Use `ResearchStore.list_brief_revisions(id)` for the ordered confirmation events and their recorded briefs. |
| Candidate | `(research_id, candidate_id)`. Use `ResearchStore.get_candidate(research_id, candidate_id)` for current candidate state and `find_candidates_by_model(research_id, model_code)` for exact code matching. Several candidates can share a code. |
| Evidence observation | `(research_id, evidence_id)`, linked to the candidate in the same session. Use `ResearchStore.get_evidence(research_id, evidence_id)` or `GET /api/research/{id}/evidence/{evidence_id}` for current or historical observations. |

The write revision detects concurrent changes to the entire session. The brief revision number advances only on confirmation or a changed confirmed brief. The store writes the snapshot and its brief revisions in one transaction. Developers should use `PUT /api/research/{id}/brief` for the application confirmation flow and load the complete state with `GET /api/research/{id}`. Internally, Python applies the change before the store persists it.

Adapters pass typed candidates and evidence into the existing research flow. For example, a price observation can set `field="price_try"`, `source_id="seller-a:VISTA-55"`, and `source_passage="31,000 TL"` alongside the source URL, check time, and verification state. For a refresh, create a new evidence ID and replace the active observation in the candidate. Reuse its source ID when it comes from the same source. The store persists the new candidate state and evidence in one revision-checked transaction. Earlier evidence IDs remain available to decision history. Reusing an evidence ID for a changed observation rolls back the write.

Schema version 3 adds `source_document` and `source_passage`. Existing saved sessions retain their original evidence. New TV demo runs include synthetic Turkish reviews for VISTA-50 and VISTA-55. Adapters supply a candidate ID and a typed `SourceDocument` with the exact model code, URL, check time, kind, mode, and full text. Use a review-specific URL when a page contains several reviews. The store commits documents and candidates together after brief confirmation. Each blank-line-separated paragraph receives a citation ID derived from the document ID and its position. The document ID hashes the observation and its session and candidate IDs, so replaying the same observation preserves citations.

Use `GET /api/research/{id}/passages?model_code=VISTA-55` to read passages with their provenance. A changed source text or check time produces a new observation. Review frequency calculations should distinguish repeat observations of the same review by source.

The [shared database roadmap](../roadmap.md#shared-database-foundation) covers dedicated product identities, run records, review themes, and decision relationships as subsequent increments. Existing fixture and manual records may lack source IDs or passages. Provider credentials stay in [session memory](model-sessions.md).

The offline retrieval baseline accepts `GET /api/research/{id}/passages/search?model_code=VISTA-55&q=kurulumu&limit=3`. It ranks whole-word matches with BM25 within the session and model. Hits carry the original SQLite passage IDs and provenance. An empty list means no lexical match. Semantic similarity and Turkish stemming are outside this baseline.

Schema version 4 retains existing guest ownership and adds the owner index to databases created before local accounts. The research API verifies the session owner before serving candidate evidence, passages, search results, and review summaries.
