---
type: Project State
title: Current State
description: Established direction, repository status, and the next milestone.
status: stable
---
# Current state

## Established

- Workspace selection menus share a themed option list. Workflow links use a common button style across account, shopping, shortlist, comparison, model settings, and administration screens.

- DeciMate will start from the product research workflow in the [proposal](references/proposal.md).
- The kickoff follows the TMS documentation layout and uses a shared [OKF v0.3 bundle](index.md). See [D-001](decisions/001-shared-knowledge.md).
- The local v0.1 prototype connected a confirmed brief, a synthetic TV or laptop catalog, the decision map, and SQLite history. The TV flow passed a browser walkthrough through selective reopening, undo, final choice, and reload.
- The original workspace is preserved in `prototypes/barebones/`, with its own frontend and API ports and SQLite file.
- The main workspace organizes saved research, brief, candidates, comparison, and final choice in one conversation. The research API accepts manual source links and stores their observations and verification in SQLite.
- The main workspace uses the connected model to draft briefs, extract candidates from supplied product excerpts, and explain the LangGraph report. New research uses the demo workflow when there is no model connection. Local accounts keep research and reusable connection settings separate in SQLite. Provider keys expire with the [model session](concepts/model-sessions.md). The [handoff checklist](playbooks/mert-agent-workflow.md) defines specialist adapter inputs and report outputs.
- Local visitors start on a dedicated sign-in screen. Registration and guest access have separate pages. Signing in opens the account workspace.
- The Decision analysis route accepts configured specialist adapters for model research. It records validated evidence in SQLite and can explain the same report with a connected model. API tests exercise the integration with local callbacks.

- The shopping workspace supports open-ended bilingual product categories (Turkish and English, without a hardcoded device allowlist) and retains `category`, budget constraints, use cases, and technical feature requirements across multi-turn conversations and edits (`needs_analysis.py`, `product_needs.py`, `research_adapters.py`, `NeedsEditor.tsx`). When a model session is connected, each chat turn emits strictly one AI assistant reply without appending an offline fallback question alongside it (`model_connection/routes.py`, `ShoppingConversation.tsx`).
- A connected model answers shopping questions in saved and new conversations using the brief, recent messages, and candidate evidence. Advice stays in the conversation. Explicit requirements still go through the brief and decision rules.
- A saved shortlist is scoped to each research conversation. Users can compare up to three saved options, review pending evidence, set aside products, restore them, and save a separate final choice.
- The administrator workspace has an overview, account search and session controls, research audits, and a filterable 30-day activity log with CSV export. An administrator can run a synthetic conversation and inspect their own structured extraction, decision map, product descriptions, and source evidence. The first local administrator sets a password using an expiring setup link generated on the API machine. Further role changes remain local operator actions.
- Automated multi-source product discovery (`POST /api/research/{id}/discover` and polling `GET /api/research/{id}/discovery`) plans clean product-level search queries across configured SQLite `sources` (`Akakçe`, `Cimri`, `Amazon Türkiye` Creators API, and admin-added HTML sources) using explicit per-source `scraping_strategy` values (`general`, `site_specific`, or `official_api`) with no silent fallback between strategies. `general` discovery locates search forms or category URLs and searches only the product name without filter interaction; `site_specific` (`SiteSpecificFilterAdapter` + `scraping/filters.py`) searches the clean product name, dynamically inspects loaded search result HTML/JSON to discover checkboxes, dropdowns, sliders, price ranges, and facet links, applies supported filters, and explicitly records unsupported requested filters for downstream product evaluation while preserving `robots.txt` rules, per-host rate limits, request budgets, and public-URL SSRF checks. Scraped listings preserve both canonical specs and arbitrary category attributes, AI classification adds quote-verified `inferred` attributes without inventing specs, identical products merge with variant guards and conflict flags, and deterministic Python rules separate `Shortlist`, `Pending`, and `Excluded` products (keeping products whose optional specifications are absent).
- Users can inspect `Pending` products to supply verified evidence or request re-verification, view a side-by-side `Feature Comparison` matrix (`/compare`, `GET /api/research/{id}/comparison`), and administrators can manage sources, test live source availability with isolated per-source status cards (`idle`, `testing`, `successful`, `failed`, `temporarily_unavailable`, `access_restricted`), and inspect `scrape_jobs`, `scrape_runs`, and structured `agent_events` in the existing Admin workspace (`/admin`, excluding private user chat and model API keys).
- Model connections support OpenAI, Anthropic, Gemini, Mistral AI (`https://api.mistral.ai/v1`), OpenRouter, and OpenAI-compatible local endpoints with flexible model IDs, session-only key updates, active-session testing (`POST /api/agent-model/session/test`), masked status display (`has_api_key`), and saved preset removal (`POST /api/agent-model/profiles/remove`).

The backend indexes attributable evidence for [model-scoped retrieval](playbooks/semantic-retrieval.md). Review summaries resolve findings to stored review passages and count distinct review URLs. Model research decision analysis retrieves attributable review excerpts for eligible candidates and asks the session model to select evidence for each preference.

Feature Comparison automatically requests analysis when model research contains compared products with stored reviews. It shows cited preference findings and missing review evidence. Administrator research inspections show candidate and indexed document counts for each run and a breakdown for the selected product.

Şikayetvar is enabled as a post-discovery complaint source. For up to two identifiable models per run, the adapter checks the public brand/model page and up to three individual complaints. Only author text containing the exact code is accepted. The shared HTTP client enforces access and crawl limits. API Plus is brand-scoped and requires partner documentation.

## Proposed direction

The [architecture](concepts/architecture.md) and [roadmap](roadmap.md) describe the broader product. [Prototype v0.1](playbooks/prototype-v0-1.md) records the smaller delivery scope and verified behavior.

## Next milestone

Configure production Amazon Creators API credentials when available, evaluate additional category-specific retail adapters respecting site access policies, and track provider choices and bounds in [open questions](questions.md).
