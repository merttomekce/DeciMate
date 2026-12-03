# Update log

## 2026-11-26

- **Creation**. Established the proposal-backed [DeciMate OKF bundle](index.md), including scope, roadmap, workstreams, technical concepts, and demo checks.
- **Update**. Added the shared design workflow and pinned Hallmark and Impeccable for the team.
- **Update**. Added the local React and FastAPI scaffold and its API health check.

## 2026-11-28

- **Implementation**. Built the full DeciMate backend (`decimate_api` domain engine, SQLite/SQLAlchemy persistence, needs analysis, research pipeline, LangGraph coordinator/specialists, Qdrant RAG with `Qwen/Qwen3-Embedding-0.6B`, session-only LiteLLM management, FastAPI v1 REST + SSE endpoints), minimal React/TypeScript/React Flow frontend, Docker Compose setup, `.env.example`, and automated backend test suite (`test_extraction.py`, `test_decision_engine.py`, `test_api_workflow.py`, `test_llm_security.py`, `test_research_rag.py`). Updated [current state](current.md).
- **Update**. Added the ChatGPT-like research workspace UI (sidebar history, 3-area workspace, Pending product inspection drawer), scrubbed internal agent details from user-facing APIs/SSE, and implemented the separate access-controlled Admin Monitoring API (`/api/v1/admin/*`), `agent_executions` recorder, `/admin` React Flow workflow monitor, and `test_admin_monitoring.py`.

## 2026-12-03

- **Update**. Added `Mistral AI` to the session-only LLM provider catalog and frontend model selector.
- **Implementation**. Built the hybrid Web Scraping and Automated Product Discovery subsystem (`decimate_api/discovery/`): wildcard `robots.txt` policy, polite rate-limited `PoliteHttpClient` (honestly reporting CAPTCHA/anti-bot challenges without bypass), DB-backed `Source` registry seeded with Akakçe, Cimri, and official Amazon Creators API (`amazon_tr`), generic configurable adapter (`generic_structured`), category-aware `ResearchPlanner`, AI-assisted classification guarded against hallucination, cross-source deduplication & conflict flagging, auto-triggered discovery upon brief confirmation, enriched Product Results cards (image, seller/price, specs, source links), and authenticated Admin Website Source Management (`/api/v1/admin/sources/*` + `SourcesManager.tsx`). Verified with `test_discovery_scraping.py` and a gentle live check of Akakçe/Cimri.
