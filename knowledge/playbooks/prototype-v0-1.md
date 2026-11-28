---
type: Playbook
title: DeciMate Prototype v0.1
description: Compact scope, contracts, verification, and continuation point.
status: stable
sources:
  - id: master
    resource: "Master Prompt — Build DeciMate, text attachment supplied on 2026-11-28"
---
# Prototype v0.1

Start with this page and [current state](../current.md). Open the linked requirements or relevant code only when needed.

## Release target

Make one simple local workspace work end to end. The user reinforced speed and a simple UI. The supplied master prompt describes the broader product.[^master]

1. Accept a free-text request and draft an editable structured brief. Separate hard conditions and preferences. Gate research on explicit confirmation.
2. Run clearly labeled synthetic research, stream progress from actual backend steps, and retain field-level provenance. Include television and laptop examples.
3. Display real candidate and requirement relationships in React Flow. Keep pending and eliminated candidates visible. Only verified hard-condition failures can trigger an automatic elimination.
4. Let the user shortlist or eliminate with a reason, undo a choice, change constraints, and select a final candidate. Keep the decision history and reopen only candidates affected by the changed requirement.
5. Restore the accepted brief, candidates, current selection, and history from SQLite.

## Boundaries

- React renders API state. FastAPI validates inputs with Pydantic. Python rules own decisions. The store writes session state and history together through SQLAlchemy.
- The brief interpreter and catalog are replaceable. Fixture observations are synthetic and the UI identifies them. Live search, Crawl4AI, LangGraph, LiteLLM, secure BYOK, and Qwen3-Embedding/Qdrant remain follow-up work. Live prices and model connectivity need separate verification.
- No provider credentials are needed for v0.1. Future credential handling follows [model sessions](../concepts/model-sessions.md). SQLite holds exact decisions and Qdrant is reserved for semantic evidence retrieval.

## Work order and checks

1. Establish database, brief, and candidate contracts. Verify brief confirmation and restoration.
2. Add fixture research, provenance, and deterministic decision rules. Verify pending evidence, hard failures, preference decisions, undo, selective reopening, final selection, and reload.
3. Wire one React workspace and verify the local journey using the README commands. Record what actually ran before updating [current state](../current.md).

## Verified on 2026-11-28

- Three API tests passed. The TV test covers the confirmation gate, SSE, fixture provenance, pending evidence, selective reopening, elimination and undo, final selection, and restoration after restarting the API. The second catalog test covers a Turkish laptop request.
- The TypeScript check and Vite build passed.
- The browser walkthrough confirmed six TV candidates, a budget change from 30,000 to 35,000 TL, an unaffected screen-size elimination, undo, and restored selection and history. A map node and a keyboard-activated list control opened candidate details. The result area stacked at 390 pixels without horizontal page overflow.

## Continue here

Expected entry points are `backend/decimate_api/research_adapters.py` for adapters, `research_routes.py` for HTTP and SSE, `decisions.py` for state transitions, and `frontend/src/App.tsx` for the workspace. Select and verify the first live adapter as a separate slice.

## Source locator

The attached master prompt has SHA-256 `af70bfaec7b2d79a2a86d76826924e6b169457c5a83fe2c62cb34ccdde1a62aa`. Sections 3–8 describe the journey and persistence, 9 records credential constraints, and 12–15 specify validation and final deliverables.

[^master]: Master Prompt — Build DeciMate, sections 2–15.
