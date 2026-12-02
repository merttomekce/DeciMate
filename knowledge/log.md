# Update log

## 2026-12-02

- **Update**. Added the [review synthesis agent](playbooks/review-synthesis.md) with model-scoped citations, distinct review counts, and refresh handling.

- **Evaluation**. Added optional Qwen and local Qdrant passage retrieval. See the [comparison record](evaluations/2026-12-02-semantic-retrieval.md) and [setup playbook](playbooks/semantic-retrieval.md).

- **Evaluation**. Recorded the [Turkish review benchmark](acceptance.md#turkish-review-retrieval-benchmark) and measured seven exact citation sets across ten BM25 queries.

- **Update**. Added bounded lexical passage search with session and model isolation and persisted citations.

- **Update**. Added version 3 source documents, citable passages, and exact-model retrieval for synthetic TV reviews. See the [database handoff](concepts/database.md).

- **Update**. Added [SQLite schema version 2](concepts/database.md) with candidate lookup by exact model code and historical evidence lookup through the existing API.

- **Update**. Added the [shared database baseline](concepts/database.md) with schema versioning and queryable brief confirmations. Pinned Visualize for team review of database and agent relationships.

- **Update**. Expanded the [roadmap](roadmap.md#shared-database-foundation) with the proposed shared database contract, developer handoffs, and migration checks for the existing prototype.

## 2026-11-28

- **Update**. Established the [v0.1 prototype plan](playbooks/prototype-v0-1.md) and verified the local demo from brief confirmation through saved decision history.
- **Update**. Preserved the v0.1 demo as a standalone Barebones snapshot for comparison with the main workspace.
- **Update**. Added the themed research workspace, side-by-side comparison, history filters, decision summary, and manual candidate evidence.

## 2026-11-26

- **Creation**. Established the proposal-backed [DeciMate OKF bundle](index.md), including scope, roadmap, workstreams, technical concepts, and demo checks.
- **Update**. Added the shared design workflow and pinned Hallmark and Impeccable for the team.
- **Update**. Added the local React and FastAPI scaffold and its API health check.
