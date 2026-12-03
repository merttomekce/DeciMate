# Update log

## 2026-12-03

- **Verification**. Added comparison review findings, source drill-down and selection restoration. See the [browser check](evaluations/2026-12-03-comparison-reviews.md).

- **Verification**. Collected an individually cited live HiFiBerry review twice and confirmed one distinct review after reopening SQLite. See the [run record](evaluations/2026-12-03-hifiberry-reviews.md).

- **Update**. Added [captured product-page review import](playbooks/review-synthesis.md#import-a-product-page) with model-scoped SQLite citations.

- **Integration**. Merged account-scoped research and specialist analysis with SQLite passage storage and historical evidence.

- **Update**. Connected Decision analysis to optional research specialists, revision-checked evidence persistence, and an explanation of the same report. Tested the [adapter handoff](playbooks/mert-agent-workflow.md) with local callbacks.
- **Verification**. A local browser smoke test displayed a cited review and an eligible TV after its price was collected from a test callback. The TV remained eligible after reload.
- **Update**. Added dedicated sign-in and registration screens, with an explicit guest workspace entry.
- **Update**. Added local sign-in and account-scoped research and connection settings. Existing research remains available in the guest workspace.
- **Verification**. Ran brief drafting, candidate extraction, compatibility checks and the decision explanation against local oMLX with two synthetic excerpts. [Model sessions](concepts/model-sessions.md)

## 2026-12-02

- **Update**. Added the [review synthesis agent](playbooks/review-synthesis.md) with model-scoped citations, distinct review counts, and refresh handling.

- **Evaluation**. Added optional Qwen and local Qdrant passage retrieval. See the [comparison record](evaluations/2026-12-02-semantic-retrieval.md) and [setup playbook](playbooks/semantic-retrieval.md).

- **Evaluation**. Recorded the [Turkish review benchmark](acceptance.md#turkish-review-retrieval-benchmark) and measured seven exact citation sets across ten BM25 queries.

- **Update**. Added bounded lexical passage search with session and model isolation and persisted citations.

- **Update**. Added version 3 source documents, citable passages, and exact-model retrieval for synthetic TV reviews. See the [database handoff](concepts/database.md).

- **Update**. Added [SQLite schema version 2](concepts/database.md) with candidate lookup by exact model code and historical evidence lookup through the existing API.

- **Update**. Added the [shared database baseline](concepts/database.md) with schema versioning and queryable brief confirmations. Pinned Visualize for team review of database and agent relationships.

- **Update**. Expanded the [roadmap](roadmap.md#shared-database-foundation) with the proposed shared database contract, developer handoffs, and migration checks for the existing prototype.

## 2026-12-01

- **Update**. Added the [agent workflow and team handoffs](playbooks/mert-agent-workflow.md). The compatibility evaluator also serves the existing Python decision rules.
- **Update**. Connected the agent report to Decision and added optional cloud BYOK and local model sessions. Verified the local OpenAI-compatible HTTP path and the cloud adapter contract.
- **Fix**. Preserved the original Host through Vite so browser-origin model requests pass the same-origin check.
- **Update**. Connected model research to brief drafting, source extraction and the decision explanation. Added local presets for endpoint and model settings while keeping API keys in session memory.

## 2026-11-28

- **Update**. Established the [v0.1 prototype plan](playbooks/prototype-v0-1.md) and verified the local demo from brief confirmation through saved decision history.
- **Update**. Preserved the v0.1 demo as a standalone Barebones snapshot for comparison with the main workspace.
- **Update**. Added the themed research workspace, side-by-side comparison, history filters, decision summary, and manual candidate evidence.

## 2026-11-26

- **Creation**. Established the proposal-backed [DeciMate OKF bundle](index.md), including scope, roadmap, workstreams, technical concepts, and demo checks.
- **Update**. Added the shared design workflow and pinned Hallmark and Impeccable for the team.
- **Update**. Added the local React and FastAPI scaffold and its API health check.
