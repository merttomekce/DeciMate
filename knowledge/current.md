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
- The backend implementation covers the core domain models, SQLite/SQLAlchemy persistence (including `sources` and `source_runs`), needs analysis with early readiness and brief confirmation gate, deterministic decision engine with reversible history and selective reopening, pending-product uncertainty details (`pending_details`), hybrid web scraping and automated product discovery (`decimate_api/discovery/` with wildcard-aware `RobotsPolicy`, `PoliteHttpClient`, source registry seeded with Akakçe, Cimri, and Amazon Creators API, category-aware `ResearchPlanner`, AI-assisted classification with hallucination guard, and cross-source deduplication/conflict detection), optional Tavily/SearXNG fallback search, Crawl4AI/HTTP retrieval, LangGraph coordinator and specialist agents, Qdrant RAG (`Qwen/Qwen3-Embedding-0.6B`, 1024-d), session-only LiteLLM credentials (including Mistral AI), user-safe SSE progress streaming, and an access-controlled Admin Panel (`/api/v1/admin/*`) for agent monitoring and Website Sources Management.
- The minimal React + TypeScript + React Flow frontend provides a ChatGPT-like research sidebar and 3-area workspace (Conversation, Current Requirements Summary auto-starting discovery on confirmation, and Shortlist/Pending Product Results displaying images, seller offers, specs, requirement checks, and clickable source links) at `/`, plus a separate authenticated Admin Workflow Monitor & Website Sources manager at `/admin`.
- Automated backend tests (`pytest` and `unittest`) and the frontend production build have been verified locally with offline test doubles for sources, HTTP transports, embeddings, and LLM calls, alongside a single-request live compliance verification against Akakçe (`32` TV listings extracted cleanly) and Cimri (honest HTTP `403` security-verification challenge reporting without bypass).

## Open choices and next steps

- Team decisions recorded in [open questions](questions.md) and [D-002](decisions/002-search-provider.md) (evaluating Tavily vs SearXNG on Turkish queries, live Crawl4AI browser runs, research bounds, and deployment policy) remain open for team review and live-environment verification.
- Visual refinement of the landing page and application UI remains deferred until team review against [DESIGN.md](../DESIGN.md) and [acceptance](acceptance.md).
