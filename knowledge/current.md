---
type: Project State
title: Current State
description: Established direction, repository status, and the next milestone.
status: stable
---
# Current state

## Established

- The [hosted demo](https://decimate-eight.vercel.app/) uses the existing Python decision rules and synthetic TV and laptop catalogs. Demo history and second-hand listings are browser-specific. Connect a [hosted model](concepts/model-sessions.md#hosted-workspace) for live discovery and photo analysis. The local app retains accounts and the shared catalog.

- [Second-hand offers](concepts/evidence.md#second-hand-offers) appear alongside web results. The workspace switches between Research and **Second Hand** in place. Second Hand has its own viewing history, shortlist and comparison. Both modes use the same account and model settings. Second Hand can use the verified primary model or a separate [vision connection](concepts/model-sessions.md#photo-model-selection). Manual listing entry remains available. Signed-in members can create, review, publish and withdraw listings. Shopping chat recognizes changes to the source filter independently of the buying brief. The shared [design foundation](../DESIGN.md) records the black and bronze palette.
- Second Hand saves new and existing account listings privately by default. Only explicitly shared listings appear to other shoppers. Listing details, photos, library entries, saved recommendations and source retrieval follow the same visibility boundary.

- Workspace selection menus share a themed option list. Workflow links use a common button style across account, shopping, shortlist, comparison, model settings, and administration screens. [Workspace motion](../DESIGN.md#workspace-theme) keeps the rail in place during page changes and respects reduced motion.

- DeciMate will start from the product research workflow in the [proposal](references/proposal.md).
- The kickoff follows the TMS documentation layout and uses a shared [OKF v0.3 bundle](index.md). See [D-001](decisions/001-shared-knowledge.md).
- The local v0.1 prototype connected a confirmed brief, a synthetic TV or laptop catalog, the decision map, and SQLite history. The TV flow passed a browser walkthrough through selective reopening, undo, final choice, and reload.
- The original workspace is preserved in `prototypes/barebones/`, with its own frontend and API ports and SQLite file.
- The main workspace organizes saved research, brief, candidates, comparison, and final choice in one conversation. The research API accepts manual source links and stores their observations and verification in SQLite.
- The main workspace uses the connected model to draft briefs, extract candidates from supplied product excerpts, and explain the LangGraph report. New research uses the demo workflow when there is no model connection. Local accounts keep research and reusable connection settings separate in SQLite. Provider keys expire with the [model session](concepts/model-sessions.md). The [handoff checklist](playbooks/mert-agent-workflow.md) defines specialist adapter inputs and report outputs.
- Local visitors start on a dedicated sign-in screen. Registration and guest access have separate pages. Signing in opens the account workspace.
- The Decision analysis route accepts configured specialist adapters for model research. It records validated evidence in SQLite and can explain the same report with a connected model. API tests exercise the integration with local callbacks.

- The shopping workspace shows the ongoing conversation beside editable needs and recommendations. The assistant captures intended use and optional specifications alongside price guidance, and asks only about a missing product type, missing price guidance, or conflicting limits. Both the conversation and the editor can change the brief. Existing products and shortlist decisions are retained and rechecked. Connected-model discovery can use a backend-configured Tavily adapter.
- A connected model answers shopping questions in saved and new conversations using the brief, recent messages, and candidate evidence. Advice stays in the conversation. Explicit requirements still go through the brief and decision rules.
- A saved shortlist is scoped to each research conversation. Users can compare up to three saved options, review pending evidence, set aside products, restore them, and save a separate final choice.
- The administrator workspace has an overview, account search and session controls, research audits, and a filterable 30-day activity log with CSV export. An administrator can run a synthetic conversation and inspect their own structured extraction, decision map, product descriptions, and source evidence. The first local administrator sets a password using an expiring setup link generated on the API machine. Further role changes remain local operator actions.
- Automated multi-source product discovery (`POST /api/research/{id}/discover` and polling `GET /api/research/{id}/discovery`) plans clean, category-independent queries across configured SQLite `sources` (`Akakçe`, `Fiyatgetir`, `Amazon Türkiye` Creators API or robots-permitted public HTML `/s?k=` + dynamic `#s-refinements` filters, `Gratis Türkiye`, `Rossmann Türkiye`, `Eve Shop`, and admin-added `generic` schema.org/HTML sources; `Watsons`, `Cimri`, and `Sephora Türkiye` are removed from active integration scope while preserving historical records) while enforcing `robots.txt` rules, per-host rate limits, centralized pagination/product caps (`2` pages, `12` unique products/source, `45` overall), request budgets, and public-URL SSRF checks. Default source rows heal drifted `adapter`/`access_method` values on startup without altering custom sources. Each scrape records 9-stage diagnostics, 11 explicit error classifications, strict listing validation, and a repeatable runner (`scraping/diagnose_live.py`). Safe redirect resolution (`scraping/redirects.py`) resolves FiyatGetir `/Redirect/Market` HTTP 302 links and validates Akakçe direct/ProductGroup JSON-LD offers into verified external retailer product URLs while keeping `discovery_source`, `retailer_name`, `retailer_product_url`, `original_offer_url`, and `comparison_product_url` separate. Product cards display direct **`Visit <Retailer>`** buttons (plus a multi-offer strip when multiple direct retailers exist) and secondary `Price discovered via ...` attribution without expanding **Details & sources**; comparison-only fallbacks are explicitly labeled `View on <Source> (comparison site)`.
- Users can inspect `Pending` products to supply verified evidence or request re-verification, view a side-by-side `Feature Comparison` matrix (`/compare`, `GET /api/research/{id}/comparison`), and administrators can manage sources, test live source availability with isolated per-source status cards (`idle`, `testing`, `successful`, `failed`, `temporarily_unavailable`, `access_restricted`), and inspect `scrape_jobs`, `scrape_runs`, and structured `agent_events` in the existing Admin workspace (`/admin`, excluding private user chat and model API keys).
- Model connections support OpenAI, Anthropic, Gemini, Mistral AI (`https://api.mistral.ai/v1`), OpenRouter, and OpenAI-compatible local endpoints with flexible model IDs, session-only key updates, active-session testing (`POST /api/agent-model/session/test`), masked status display (`has_api_key`), and saved preset removal (`POST /api/agent-model/profiles/remove`).

The backend indexes attributable evidence for [model-scoped retrieval](playbooks/semantic-retrieval.md). Review summaries resolve findings to stored review passages and count distinct review URLs. Model research decision analysis retrieves attributable review excerpts for eligible candidates and asks the session model to select evidence for each preference.

The shared passage retriever is also used by price and screen specialists, the public passage search API, connected shopping chat and decision explanations. It searches review, offer and specification excerpts within the current owner's research and exact product model. Numeric values parsed from retrieved passages stay unverified; deterministic compatibility still uses the existing structured evidence rules.

Feature Comparison automatically requests analysis when model research contains compared products with stored reviews. It shows cited preference findings and missing review evidence. Administrator research inspections show candidate and indexed document counts for each run and a breakdown for the selected product.

The former Şikayetvar adapter is disabled. An owner can supply a public product page's JSON-LD using `POST /api/research/{id}/candidates/{candidate_id}/review-pages` with `{ "url": "https://...", "html": "..." }`. The importer accepts individually cited `Review` entries under a `Product` whose model matches the candidate exactly and marks them `manual`. Existing saved research retains its original evidence; corrected parsing applies on a new discovery run.

## Proposed direction

The [architecture](concepts/architecture.md) and [roadmap](roadmap.md) describe the broader product. [Prototype v0.1](playbooks/prototype-v0-1.md) records the smaller delivery scope and verified behavior.

## Next milestone

Configure production Amazon Creators API credentials when available, evaluate additional category-specific retail adapters respecting site access policies, and track provider choices and bounds in [open questions](questions.md).

Product detail pages are the only automated review path: schema.org `Product.review` entries found on configured research sources are stored as live, model-scoped review passages with the product page or review URL as provenance. An inaccessible or missing review section produces no fabricated reviews.

Hosted discovery runs configured retail scraping first. When it finds no products, it uses Tavily if `DECIMATE_TAVILY_API_KEY` is configured in the deployment environment; a second-hand source choice adds used-listing terms to that search. Model-grounded web excerpts are indexed as attributable offer passages and returned to the browser for the next stateless hosted request. Local published second-hand candidates are indexed as offer and seller-statement passages using the listing URL and buyer research scope, including listings without a manufacturer model code.
