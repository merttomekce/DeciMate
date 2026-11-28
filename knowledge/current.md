---
type: Project State
title: Current State
description: Established direction, repository status, and the next milestone.
status: stable
---
# Current state

## Established

- DeciMate starts from the product research workflow in the [proposal](references/proposal.md).
- The repository follows the TMS documentation layout and uses a shared [OKF v0.3 bundle](index.md). See [D-001](decisions/001-shared-knowledge.md).
- The backend implementation covers the core domain models, SQLite/SQLAlchemy persistence, needs analysis with early readiness and brief confirmation gate, deterministic decision engine with reversible history and selective reopening, pending-product uncertainty details (`pending_details`), replaceable Tavily/SearXNG search adapters, Crawl4AI/HTTP retrieval and grounded Pydantic extraction, LangGraph coordinator and specialist agents, Qdrant RAG (`Qwen/Qwen3-Embedding-0.6B`, 1024-d), session-only LiteLLM credentials, user-safe SSE progress streaming, and an access-controlled Admin Monitoring API (`/api/v1/admin/*`) backed by `agent_executions`.
- The minimal React + TypeScript + React Flow frontend provides a ChatGPT-like research sidebar and 3-area workspace (Conversation, Current Requirements Summary, and Shortlist/Pending Product Results with pending inspection) at `/`, plus a separate authenticated Admin Workflow Monitor at `/admin`.
- Automated backend tests (`pytest` and `unittest`) and the frontend production build have been added and verified locally with offline test doubles for search, fetch, embeddings, and LLM calls.

## Open choices and next steps

- Team decisions recorded in [open questions](questions.md) and [D-002](decisions/002-search-provider.md) (evaluating Tavily vs SearXNG on Turkish queries, live Crawl4AI browser runs, research bounds, and deployment policy) remain open for team review and live-environment verification.
- Visual refinement of the landing page and application UI remains deferred until team review against [DESIGN.md](../DESIGN.md) and [acceptance](acceptance.md).
