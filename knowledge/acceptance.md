---
type: Acceptance Plan
title: Prototype Acceptance
description: Scenarios for checking the proposed prototype.
status: draft
sources:
  - id: proposal
    resource: references/proposal.md
---
# Prototype acceptance

These planned checks exercise the proposed flow. The [decision model](concepts/decision-model.md) and [evidence contract](concepts/evidence.md) give the details for fixture design.[^proposal]

| Check | Scenario | Expected result |
| --- | --- | --- |
| A1 · Brief gate | Enter a TV request with budget, screen-size minimum, and optional installments. Edit the draft before confirming. | No research starts before confirmation. The confirmed brief preserves must-haves and preferences. |
| A2 · Evidence audit | Check a specification and a seller offer. Introduce conflicting data for one feature. | Each verified finding links to an exact-model source and check time. The conflicting candidate stays pending. |
| A3 · Decisions | Evaluate a verified over-budget TV and ask to remove a less-preferred candidate. Undo the preference decision. | The hard failure is recorded automatically. Preference removal follows user approval and can be reversed without losing history. |
| A4 · Selective reopening | Raise the budget from 30,000 to 35,000 TL while retaining the minimum screen size. | The budget-dependent result is rechecked. The screen-size failure remains recorded. A candidate with unresolved evidence remains pending. |
| A5 · Save / resume | Reload a saved shortlist with a stale offer. | The brief, map, history, evidence, and open uncertainties return. The stale offer is flagged for refresh. |
| A6 · Model session | Connect using a test credential, then disconnect or expire the session. | The backend clears the credential. The saved research remains loadable. The browser, SQLite, logs, and export contain no provider key. |
| A7 · Live prototype | Find 6–10 candidates with Turkey-focused offers for the primary scenario and include a user link. Try a second product category. | The UI shows bounded progress, retains candidate reasons, and adapts the brief to the new category. |

The implementation also has a [second-hand verification record](concepts/resale-check.md) for seller review, shared discovery and withdrawal.

Record actual checks and outcomes using the [verification template](templates/verification.md).

[^proposal]: DeciMate Project Proposal, slides 4–9.
