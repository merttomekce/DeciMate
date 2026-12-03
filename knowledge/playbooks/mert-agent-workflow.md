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
- [ ] Agree on ID conventions, normalized price, and review preference labels with the team.
- [ ] Wire the real specialist adapters and run a single live session through the API. Use adapter timeouts and map temporary unavailability to `SpecialistUnavailable`.

## Handoff

| Owner | Input to the workflow or its caller | What to agree on |
| --- | --- | --- |
| İlayda · UI and Needs Analysis | Confirmed `Research.brief` with hard limits and preference labels. | Preserve the confirmation gate and use the report's advisory fields in candidate details. |
| Aksen · Backend, Technical Specification, and Price Research | Stable `Candidate.id` values, initial candidate discovery, and specification or price callbacks. | Return `Mapping[candidate_id, Sequence[Evidence]]` for the requested candidates. Specs supply `screen_inches`; prices supply `price_try` in TRY for the applicable offer. |
| Melih · Database, RAG, and User Experience | An optional callback that returns cited `PreferenceFinding` records. | Use the brief's preference labels and keep the original URL and timezone-aware check time. |
| Mert · Orchestration, compatibility, and decision support | `build_research_graph(...).invoke({"research": snapshot})`. | Consume `report` for checks and advice. Use the returned `candidates` for newly collected observations after applying backend validation. |

The workflow leaves the input snapshot intact. Advice carries evidence IDs. Live and manual observations require source URLs and usable timestamps. Conflicting verified values stay pending. The initial contract considers distinct fresh values for the same field a conflict. Price Research should resolve alternatives to the applicable offer when several retailers report different prices.

## Run independently

From the repository root, run both commands after `uv --directory backend sync --locked`.

```sh
uv --directory backend run --locked python -m decimate_api.agents
uv --directory backend run --locked python -m unittest discover -s tests -p test_agent_workflow.py -v
```

The entry point is `backend/decimate_api/agents/workflow.py`. The default TV fixture returns two eligible, two incompatible, and two pending candidates. The specialist tests inject local callbacks. Decision calls the live application route for existing candidate evidence. Real specialist adapters remain a team handoff.

[^assignment]: User-supplied team assignment screenshot and task request, 2026-12-01.
[^graph]: LangGraph Graph API, state, nodes, and conditional edges.
