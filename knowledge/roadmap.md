---
type: Roadmap
title: Implementation Roadmap
description: Proposed milestones, dependencies, and exit checks.
status: draft
sources:
  - id: proposal
    resource: references/proposal.md
---
# Implementation roadmap

The sequence below is a kickoff proposal. The end-to-end target comes from the delivery slide.[^proposal]

| Milestone | Deliverable | Exit check |
| --- | --- | --- |
| M1 · Foundation | React and FastAPI skeleton, fixture-backed brief confirmation, one saved decision record, and an initial decision map. | Confirm a fixture brief, see a candidate and reason, reload, and recover the same state. |
| M2 · Decision workflow | Reversible history, pending evidence, user-confirmed preference decisions, and selective reopening. | Run the decision and persistence scenarios from [acceptance](acceptance.md) without external model or search dependencies. |
| M3 · Research and model adapters | Search provider spike, bounded extraction, Qdrant passage retrieval, LangGraph coordination, LiteLLM routing, and session-scoped credentials. | Audit a cited passage and exact model identity, see a fresh offer and pending conflict, and verify expiry and disconnect. |
| M4 · Demo | Working 6–10 candidate research flow with Turkey-focused offers and user links. | Run the TV example, then try a different category and confirm saved research can be reopened. |

Research and model adapter spikes can start alongside M1 using fixtures and independently agreed interfaces. The live flow depends on the decision rules and evidence contract.

## Shared database foundation

Prepare the shared SQLite and SQLAlchemy persistence contract before wiring live adapters into the application. The existing prototype stores each research session as a revisioned JSON snapshot. Use that snapshot as the migration baseline and keep the existing API behavior while moving data to dedicated tables where relationships or independent queries warrant it. The following are proposed logical records. Physical table boundaries and migration tooling remain open for team review.

| Records | Developer handoff |
| --- | --- |
| Research sessions, brief revisions, and conditions | The interface and API can list and restore sessions, edit the brief, and identify the confirmed revision and its hard conditions and preferences. Research runs use that confirmed revision. |
| Product identities, candidates, and research runs | Research adapters can associate an exact model with a candidate in a specific session. The API can report run status and restore the candidate map. |
| Source observations, passages, and structured evidence | Spec, price, and review adapters share stable source and evidence IDs, exact model identity, source URLs, check times, and verification state. Offers include seller and payment terms. Refreshed offers preserve earlier observations. Review themes link to the supporting reviews. |
| Decision events and final selection | The decision engine can store an event with its candidate, brief revision, conditions, evidence, and prior and resulting states. Undo and selective reopening preserve the history. The interface can restore the shortlist and final selection. |

1. Map existing saved fields to the shared contract. Document relationships, stable IDs, allowed write paths, and a migration strategy for existing snapshots.
2. Provide versioned migrations, small deterministic fixtures, and documented store operations for creating a session, saving a confirmed brief, recording evidence, and reading back a candidate and its decision history. Share API examples with the interface developers and typed input examples with adapter developers.
3. Verify that a legacy session opens, a new session survives reload, concurrent writes preserve the existing revision check, and a refreshed offer leaves the evidence behind an earlier decision accessible. Use a shared fixture to exercise both the API and the adapter write path.
4. Build passage retrieval and review synthesis on this contract. Qdrant indexes passages by stable IDs and can be rebuilt from persisted source data. Python applies decision transitions and provider credentials stay in backend session memory.

The first database increment adds a versioned SQLite migration and queryable confirmed brief revisions. The second adds exact model lookup and persistent evidence observations that outlive refreshes. See the [database handoff](concepts/database.md) for the implemented contract and remaining work.

Start with the [M1 kickoff](playbooks/first-milestone.md) and use [workstreams](team.md) to coordinate parallel contributions.

[^proposal]: DeciMate Project Proposal, slides 8–9.
