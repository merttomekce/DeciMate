---
type: Playbook
title: Mert's Agent Workflow
description: Implementation checklist and handoffs for orchestration and decision support.
status: stable
sources:
  - id: assignment
    resource: "Team assignment screenshot and Mert's explicit scope shared on 2026-12-01"
  - id: graph
    resource: https://docs.langchain.com/oss/python/langgraph/graph-api
    title: LangGraph Graph API
---
# Mert's agent workflow

Mert owns LangGraph coordination, Needs and Compatibility, and Decision Support. The split below follows the team allocation Mert shared.[^assignment]

## Checklist

- [x] Define inputs and outputs on top of the existing brief, candidate, and evidence models.
- [x] Share deterministic hard-constraint checks with the application decision engine. Return a result, reason, and evidence IDs for each constraint.
- [x] Produce read-only trade-offs and next steps. Keep current user exclusions and require explicit confirmation for preference decisions.
- [x] Compile the LangGraph workflow. Gate on brief confirmation, call optional specialists only for relevant candidates, and test without external services.[^graph]
- [x] Expose the report in Decision and add cloud BYOK and local model connections for brief drafting, extraction from supplied excerpts, and decision explanations. See [model sessions](../concepts/model-sessions.md).
- [x] Connect the Decision analysis route to optional specialist adapters. Save validated observations with revision checks. Pass the same report to the optional model explanation.
- [ ] Agree on ID conventions, normalized price, and review preference labels with the team.
- [ ] Verify a complete connected-model run against real sources. Add live follow-up callbacks to the optional specification and price nodes if those nodes should fetch missing evidence during analysis.

## Handoff

| Owner | Input to the workflow or its caller | What to agree on |
| --- | --- | --- |
| İlayda · UI and Needs Analysis | Confirmed `Research.brief` with hard limits and preference labels. | Preserve the confirmation gate and use the report's advisory fields in candidate details. |
| Aksen · Backend, Technical Specification, and Price Research | Stable `Candidate.id` values, initial candidate discovery, and specification or price callbacks. | Return `Mapping[candidate_id, Sequence[Evidence]]` for the requested candidates. Specs supply `screen_inches`; prices supply `price_try` in TRY for the applicable offer. |
| Melih · Database, RAG, and User Experience | An optional callback that returns cited `PreferenceFinding` records. | Use the brief's preference labels and keep the original URL and timezone-aware check time. |
| Mert · Orchestration, compatibility, and decision support | `create_app(specialists={"specifications": ..., "prices": ..., "experiences": ...})`. | The analysis route runs the graph, records valid evidence, and returns the report and current research snapshot. |

The workflow leaves the input snapshot intact. Advice carries evidence IDs. Live and manual observations require source URLs and usable timestamps. Conflicting verified values stay pending. The initial contract considers distinct fresh values for the same field a conflict. Price Research should resolve alternatives to the applicable offer when several retailers report different prices.

`POST /api/agent-model/research/{id}/analysis` uses saved candidates after brief confirmation. Configured specialists run only for model research. Supply `{ "explain": true }` to explain the same report with the active model session. The response contains `research`, `report`, `explanation`, and `explanation_error`. The existing analysis GET reads saved evidence. Decision shows specialist outcomes and links to cited review findings from its latest run.

The default discovery flow collects prices and specifications through source adapters before running compatibility. The separate LangGraph price and specification nodes accept optional callbacks for missing observations. Feature Comparison requests review analysis when compared model-research products have stored reviews. Shopping replies also receive the read-only LangGraph next step and trade-offs when a confirmed search has candidates.

Adapters own their I/O timeouts. Raise `SpecialistUnavailable` or `TimeoutError` for temporary failures. The graph records the specialist as unavailable and continues. An observation from a live specialist needs an immutable evidence ID, the `live` mode, an HTTP(S) source URL without embedded credentials, and a timezone-aware check time. A verified value also needs a quoted source passage. Recorded evidence triggers the same Python evaluation as saved research. Stale automatic exclusions can be rechecked, and explicit user exclusions still apply.

## Run independently

From the repository root, run both commands after `uv --directory backend sync --locked`.

```sh
uv --directory backend run --locked python -m decimate_api.agents
uv --directory backend run --locked python -m unittest discover -s tests -p 'test_agent*.py' -v
uv --directory backend run --locked python -m unittest discover -s tests -p 'test_scraping_discovery.py' -k model_research_flows -v
```

The entry point is `backend/decimate_api/agents/workflow.py`. The default TV fixture returns two eligible, two incompatible, and two pending candidates. Tests inject local callbacks and exercise the FastAPI request, SQLite evidence, the model prompt, failure behavior, and concurrent edits. The full API scenario uses simulated retailer HTTP responses and model outputs to verify brief drafting, confirmation, scraped prices and specs, compatibility, sourced reviews, decision support, and chat in one saved research session.

[^assignment]: User-supplied team assignment screenshot and task request, 2026-12-01.
[^graph]: LangGraph Graph API, state, nodes, and conditional edges.
