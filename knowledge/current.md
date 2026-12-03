---
type: Project State
title: Current State
description: Established direction, repository status, and the next milestone.
status: stable
---
# Current state

## Established

- DeciMate will start from the product research workflow in the [proposal](references/proposal.md).
- The kickoff follows the TMS documentation layout and uses a shared [OKF v0.3 bundle](index.md). See [D-001](decisions/001-shared-knowledge.md).
- The local v0.1 workspace connects a confirmed brief, a synthetic TV or laptop catalog, the decision map, and SQLite history. The TV flow passed a browser walkthrough through selective reopening, undo, final choice, and reload.
- The original workspace is preserved in `prototypes/barebones/`, with its own frontend and API ports and SQLite file.
- The main workspace organizes saved research, brief, candidates, comparison, final choice, and history. It accepts manual source links and stores their observations and user verification in SQLite.
- The main backend has a [versioned SQLite baseline](concepts/database.md) with queryable brief revisions, candidates, and current and historical evidence. It retains the existing research snapshot API.
- The main workspace uses the connected model to draft briefs, extract candidates from supplied product excerpts, and explain the LangGraph report. New research uses the demo workflow when there is no model connection. Local accounts keep research and reusable connection settings separate in SQLite. Provider keys expire with the [model session](concepts/model-sessions.md). The [handoff checklist](playbooks/mert-agent-workflow.md) defines specialist adapter inputs and report outputs.
- Local visitors start on a dedicated sign-in screen. Registration and guest access have separate pages. Signing in opens the account workspace.
- The Decision analysis route accepts configured specialist adapters for model research. It records validated evidence in SQLite and can explain the same report with a connected model. API tests exercise the integration with local callbacks.

## Proposed direction

The [architecture](concepts/architecture.md) and [roadmap](roadmap.md) describe the broader product. [Prototype v0.1](playbooks/prototype-v0-1.md) records the smaller delivery scope and verified behavior.

## Next milestone

The main backend stores source documents and paragraphs for new TV demo runs. The first retrieval endpoint ranks exact-model passages by lexical relevance. The [Turkish review benchmark](acceptance.md#turkish-review-retrieval-benchmark) records baseline results for ten questions. The [semantic comparison](evaluations/2026-12-02-semantic-retrieval.md) measured 8/10 with Qwen and local Qdrant. The [review synthesis endpoint](playbooks/review-synthesis.md) groups favorable and unfavorable experiences with SQLite citations. Its fixture flow and model response validation have automated coverage. The first review importer accepts captured product-page JSON-LD with review-specific URLs and exact model identity. Its API test uses synthetic HTML. The [HiFiBerry adapter](evaluations/2026-12-03-hifiberry-reviews.md) fetched one independently citable review for a single hardware SKU. The comparison view presents review findings with expandable citations and restores selected candidates on URL reload. See the [browser verification](evaluations/2026-12-03-comparison-reviews.md). In parallel, choose the first live adapter and verify its inputs, provenance, and failure behavior with the existing brief and research interfaces. Track provider choices and bounds in [open questions](questions.md).
