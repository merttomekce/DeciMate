---
type: Team Plan
title: Four-Person Workstreams
description: Four proposed ownership areas and their handoffs.
status: draft
sources:
  - id: proposal
    resource: references/proposal.md
---
# Four-person workstreams

The proposal names İlayda Gündüz, Mert Tömekçe, Aksen Alkan, and Hayri Melih Alan. Agree on primary ownership at kickoff.[^proposal]

| Workstream | First deliverable | Handoff |
| --- | --- | --- |
| Interface and decision map | Brief confirmation UI and a fixture-backed candidate map in React and React Flow. | Agree on brief, candidate reason, and progress event shapes with the API owner. |
| API, decisions, and persistence | FastAPI boundary, Python rules, and a saved fixture decision in SQLite. | Give the UI a repeatable API fixture and the research owner an evidence input contract. |
| Research and evidence | Compare Tavily and SearXNG on representative Turkish product results. Define extract and citation fixtures. | Supply normalized evidence records to the decision and orchestration workstreams. |
| Agent coordination and model sessions | Map LangGraph steps and specify LiteLLM routing and the credential lifecycle. | Agree on brief gating and event shapes with the API owner. Supply a local fake model for shared verification. |

Pair on M1 integration and review cross-workstream changes together. The [kickoff playbook](playbooks/first-milestone.md) records the handoff order.

[^proposal]: DeciMate Project Proposal, slide 1.
