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

Start with the [M1 kickoff](playbooks/first-milestone.md) and use [workstreams](team.md) to coordinate parallel contributions.

## Product comparison

The comparison matrix displays the rating and count when available. Product details retain written review summaries. The research audit summarizes indexed research documents by kind and candidate.

[^proposal]: DeciMate Project Proposal, slides 8–9.
