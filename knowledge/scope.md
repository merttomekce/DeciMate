---
type: Requirements
title: Scope and Requirements
description: Proposal requirements and prototype boundaries.
status: draft
sources:
  - id: proposal
    resource: references/proposal.md
---
# Scope and requirements

The deck describes a guided workflow for users who have trouble choosing among products. The table turns the proposed behavior into referenceable requirements.[^proposal]

| ID | Proposed behavior | Slide |
| --- | --- | --- |
| R1 | Ask follow-up questions, separate must-haves from preferences, and let the user edit or confirm the brief before research starts. | 4 |
| R2 | Research relevant candidates from web sources and user-supplied links. Capture exact model identity, specifications, prices and terms, and recurring review themes. | 5 |
| R3 | Keep the source passage, URL, model code, and check time. Explain claims with sources and keep conflicting or missing facts pending. | 5 |
| R4 | Show shortlisted, pending, and eliminated candidates with the reason and decision history for each. | 6–7 |
| R5 | Filter only verified hard-condition failures automatically. Require user approval for preference-based elimination. Support undo and selective reopening when a condition changes. | 7 |
| R6 | Restore the brief, map, sources, and history after reload. Refresh stale offers when research resumes. | 7, 9 |
| R7 | Support local or self-hosted OpenAI-compatible endpoints and cloud BYOK. Keep provider keys in backend memory for the session. | 9 |

The first web prototype targets 6–10 candidates, Turkey-focused offers, and bounded research. The TV scenario illustrates the flow. Search provider, hosting, schedule, and spending limits remain open. See [architecture](concepts/architecture.md), [acceptance](acceptance.md), and [open questions](questions.md).[^proposal]

[^proposal]: DeciMate Project Proposal, slides 3–9.
