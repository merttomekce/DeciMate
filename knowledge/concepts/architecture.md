---
type: Architecture
title: Proposed Architecture
description: Proposed stack and separation between product state and the evidence index.
status: draft
sources:
  - id: proposal
    resource: ../references/proposal.md
---
# Proposed architecture

The proposal puts React with TypeScript and React Flow in the browser, connected to FastAPI for application actions and SSE progress. LangGraph coordinates needs clarification, specification research, price research, review synthesis, and decision support. LiteLLM routes model requests.[^proposal]

| Component | Proposed responsibility |
| --- | --- |
| React, TypeScript, React Flow | Brief editing and confirmation, progress, decision map, evidence, and saved results. |
| FastAPI and SSE | Validate requests and stream research progress to the browser. |
| LangGraph and LiteLLM | Coordinate specialists and call the session's chosen model. |
| Crawl4AI and Pydantic | Extract and validate evidence from discovered URLs and user links. Tavily and SearXNG are search adapter candidates. |
| Qdrant and Qwen3-Embedding-0.6B | Index evidence passages with the proposed fixed 1024-dimensional vectors and retrieve passages for citations. |
| SQLite and SQLAlchemy | Persist the confirmed brief, decisions, reasons, and history. Python rules apply state changes. |

The application reads candidate state from SQLite and retrieves passage evidence from Qdrant. Link evidence and decisions by stable identifiers so a vector index refresh leaves the decision history intact. Keep agent suggestions behind the application rules and user confirmation gates. These boundaries are a kickoff design derived from the deck.[^proposal]

## Search activity

Conversation shows the latest product search alongside the turn that triggered it. Local discovery polls the owner-scoped job endpoint every half second and resumes an existing job after reload. Public steps contain only names and statuses. Tool arguments and raw agent logs remain private.

A source that returns an empty list shows **No products**. An exception during retrieval still shows **Failed**. **Extra product details** refers to the optional classification of [unrecognized fields](evidence.md#product-discovery). If that step fails, matching can still use the specifications extracted directly from sources.

For hosted model searches the client requests newline-delimited JSON. The HTTP response carries progress snapshots followed by a result, a browser model request or an error. The browser records the final timeline with the saved search. Specialist outcomes appear when analysis returns. Reloading during a hosted request cannot resume the temporary server job. The sample catalog does not simulate agents.

See [decision model](decision-model.md), [evidence](evidence.md), and [model sessions](model-sessions.md).

[^proposal]: DeciMate Project Proposal, slides 5–9.
