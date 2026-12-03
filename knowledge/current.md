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
- The local v0.1 prototype connected a confirmed brief, a synthetic TV or laptop catalog, the decision map, and SQLite history. The TV flow passed a browser walkthrough through selective reopening, undo, final choice, and reload.
- The original workspace is preserved in `prototypes/barebones/`, with its own frontend and API ports and SQLite file.
- The main workspace organizes saved research, brief, candidates, comparison, and final choice in one conversation. The research API accepts manual source links and stores their observations and verification in SQLite.
- The main workspace uses the connected model to draft briefs, extract candidates from supplied product excerpts, and explain the LangGraph report. New research uses the demo workflow when there is no model connection. Local accounts keep research and reusable connection settings separate in SQLite. Provider keys expire with the [model session](concepts/model-sessions.md). The [handoff checklist](playbooks/mert-agent-workflow.md) defines specialist adapter inputs and report outputs.
- Local visitors start on a dedicated sign-in screen. Registration and guest access have separate pages. Signing in opens the account workspace.
- The Decision analysis route accepts configured specialist adapters for model research. It records validated evidence in SQLite and can explain the same report with a connected model. API tests exercise the integration with local callbacks.

- The shopping workspace shows the ongoing conversation beside editable needs and recommendations. The assistant captures intended use and optional specifications alongside price guidance, and asks only about a missing product type, missing price guidance, or conflicting limits. Both the conversation and the editor can change the brief. Existing products and shortlist decisions are retained and rechecked. Connected-model discovery can use a backend-configured Tavily adapter.
- A saved shortlist is scoped to each research conversation. Users can compare up to three saved options, review pending evidence, set aside products, restore them, and save a separate final choice.
- The administrator workspace has an overview, account search and session controls, research audits, and a filterable 30-day activity log with CSV export. An administrator can run a synthetic conversation and inspect their own structured extraction, decision map, product descriptions, and source evidence. The first local administrator sets a password using an expiring setup link generated on the API machine. Further role changes remain local operator actions.

## Proposed direction

The [architecture](concepts/architecture.md) and [roadmap](roadmap.md) describe the broader product. [Prototype v0.1](playbooks/prototype-v0-1.md) records the smaller delivery scope and verified behavior.

## Next milestone

Agree on the shared evidence fields and connect the first real specialist adapter. Verify provenance, failure behavior, and progress on a real-source run. Track provider choices and bounds in [open questions](questions.md).
