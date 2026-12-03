# DeciMate

DeciMate is a backend-first, AI-assisted product research and purchase decision-support application. It turns natural-language needs into a structured, user-confirmed purchasing brief, researches candidate products with full evidence provenance, evaluates mandatory requirements deterministically in Python, and maintains a persistent, reversible decision map across sessions.

## Architecture Overview

- **Domain & Deterministic Decision Engine** (`backend/decimate_api/domain/`): Pure Python requirement extraction, category profiles, Turkish/English specification normalization, product identity/variant matching, and deterministic constraint evaluation (`Active`, `Pending`, `Eliminated`, `Shortlisted`). Preferences never trigger automatic elimination.
- **Persistence & Read Models** (`backend/decimate_api/db/`, `backend/decimate_api/services/`): SQLite + SQLAlchemy store purchasing briefs, brief revisions, candidates, time-stamped evidence rows, and an append-only `decision_events` ledger. Selective reopening re-evaluates only candidates affected by a changed requirement. The decision map API (`/api/v1/sessions/{id}/decision-map`) exposes a UI-independent graph.
- **Research & Automated Product Discovery** (`backend/decimate_api/discovery/`, `backend/decimate_api/research/`): Hybrid architecture combining a polite `robots.txt`-compliant HTTP engine (`PoliteHttpClient` + `RobotsPolicy`), persistent `Source` registry (seeded with `Akakçe`, `Cimri`, and `Amazon Türkiye`), category-aware `ResearchPlanner`, website-specific adapters + generic structured adapter, AI-assisted field classification (guarded against inventing unverified specs), cross-source deduplication & conflict flagging, and optional Tavily/SearXNG fallback search. Never bypasses CAPTCHAs, authentication, or anti-bot challenges; blocked or credential-missing sources are reported in source health.
- **Agent Orchestration** (`backend/decimate_api/agents/`): LangGraph coordinator routing `NeedsAnalysisAgent`, `discovery`, `SpecAgent`, `PriceAgent`, `ExperienceAgent`, and `DecisionSupportAgent` with real-time progress over SSE.
- **RAG** (`backend/decimate_api/rag.py`): Qdrant index using the fixed 1024-dimensional embedding model `Qwen/Qwen3-Embedding-0.6B` (`sentence-transformers`) with source URL, product, and timestamp metadata. SQLite remains the sole source of truth for application state.
- **Session-Only LLM Credentials** (`backend/decimate_api/llm/`): LiteLLM interface supporting local OpenAI-compatible servers (Ollama, LM Studio, oMLX, vLLM) and 10 cloud BYOK providers (including Mistral AI). API keys stay strictly in backend server memory tied to an opaque `HttpOnly` cookie, are redacted from logs/errors, and expire via server-enforced TTL.
- **Minimal Frontend** (`frontend/`): Replaceable React + TypeScript + React Flow client featuring a ChatGPT-like research sidebar (`+ New Product Research`, saved research history) and a 3-area workspace (Conversation, Current Requirements Summary, and automated Product Results with Shortlist + Pending inspection, images, seller offers, specs, and clickable source links), consuming `/api/v1/*` and SSE without duplicating business logic.
- **Admin Monitoring & Website Sources Panel** (`/admin` and `/api/v1/admin/*`): Access-controlled developer/operator interface with React Flow agent workflow visualization, live SSE execution inspection, and a Website Sources Management view to add, edit, enable/disable, test, and inspect errors/runs for discovery sources. Fail-closed unless `DECIMATE_ADMIN_TOKEN` or `DECIMATE_ADMIN_PASSWORD` is configured.

## External Services & Setup Notes

- **Automated Product Discovery & Sources**: Confirming requirements automatically triggers discovery across enabled sources in `/admin` (`Website Sources`). Akakçe uses permitted structured category/detail extraction; Cimri is monitored in compliance with its `robots.txt` and anti-bot challenge reporting; Amazon Türkiye uses the **official Amazon Creators API v1** (set `DECIMATE_AMAZON_CREATORS_CREDENTIAL_ID`, `DECIMATE_AMAZON_CREATORS_CREDENTIAL_SECRET`, and `DECIMATE_AMAZON_PARTNER_TAG`). New websites can be configured in the Admin Panel without modifying the core engine.
- **Optional Web Search Fallback**: Optionally set `DECIMATE_SEARCH_PROVIDER=tavily` with `DECIMATE_TAVILY_API_KEY`, or `DECIMATE_SEARCH_PROVIDER=searxng` with `DECIMATE_SEARXNG_URL` to supplement configured website sources. Direct user URLs remain available as an optional override.
- **Crawl4AI Browser**: Installing `[crawl]` pulls `crawl4ai`; run `crawl4ai-setup` once to install Playwright browsers. If Playwright browsers are unavailable, the fetcher automatically falls back to plain HTTP retrieval and logs a warning.
- **Embeddings (`Qwen/Qwen3-Embedding-0.6B`)**: First live RAG indexing/search downloads `Qwen/Qwen3-Embedding-0.6B` via Hugging Face / `sentence-transformers` (1024-d). Set `DECIMATE_RAG_ENABLED=false` to disable vector indexing/search.
- **LLM Models**: Configured per browser session in the UI (`Model Settings`) or via `PUT /api/v1/llm`. Needs analysis, research extraction, and decision support fall back to deterministic rules when no LLM is connected. For local endpoints on a hosted server, remember `localhost` refers to the backend host, not the user's browser machine.
- **Admin Monitoring**: Set `DECIMATE_ADMIN_TOKEN` and/or `DECIMATE_ADMIN_PASSWORD` (with `DECIMATE_ADMIN_USERNAME`, default `admin`) in `.env` to enable `/admin` and `/api/v1/admin/*`. Leaving both unset keeps all admin endpoints disabled (`503`).

## Run Locally

Copy `.env.example` to `.env` if you want custom settings (optional).

**Backend** (Python 3.13 + `uv`):

```sh
cd backend
uv sync --extra crawl --extra embeddings
uv run uvicorn decimate_api.main:app --host 127.0.0.1 --port 8000 --reload
```

**Frontend** (Node.js 22.12+):

```sh
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173/`. Vite proxies `/api` requests to FastAPI on port `8000`.
Interactive OpenAPI documentation is available at `http://127.0.0.1:8000/docs` (schema at `/openapi.json`).

## Run with Docker Compose

```sh
cp .env.example .env
docker compose up --build
```

- Frontend: `http://localhost:8080`
- Backend API & OpenAPI docs: `http://localhost:8000/docs`
- Qdrant: `http://localhost:6333`
- Optional local SearXNG: `docker compose --profile searxng up --build` (and set `DECIMATE_SEARCH_PROVIDER=searxng`, `DECIMATE_SEARXNG_URL=http://searxng:8080`)

## Verify Changes

```sh
cd backend && uv run pytest -v
cd backend && uv run python -m unittest discover -s tests
npm --prefix frontend run build
```

## Project Knowledge

| Topic | Where to look |
| --- | --- |
| Shared project knowledge | [OKF bundle](knowledge/index.md) |
| Proposed workflow and technology | [Scope](knowledge/scope.md) · [Architecture](knowledge/concepts/architecture.md) |
| Milestones and workstreams | [Roadmap](knowledge/roadmap.md) · [Team workstreams](knowledge/team.md) |
| Demo checks and unresolved choices | [Acceptance](knowledge/acceptance.md) · [Open questions](knowledge/questions.md) |
| Interface design | [Shared design guidance](DESIGN.md) · [Team workflow](CONTRIBUTING.md#design-work) |
