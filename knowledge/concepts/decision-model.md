---
type: Domain Concept
title: Decision Model
description: Candidate states, history, and selective reopening.
status: draft
sources:
  - id: proposal
    resource: ../references/proposal.md
---
# Decision model

A confirmed brief separates hard conditions from preferences. The map shows shortlisted, pending, and eliminated candidates. A verified hard failure may eliminate a candidate automatically. Preference-based eliminations require a user decision. Missing or conflicting evidence leaves the candidate pending.[^proposal]

## Proposed record shape

Each decision event should keep the candidate ID, brief revision, relevant condition IDs, evidence IDs, actor, time, reason, and previous and resulting states. Stable condition IDs let a brief edit identify which recorded reasons need rechecking. Undo should create a subsequent event so the original reason stays visible.

| Brief edit or action | Expected map behavior |
| --- | --- |
| A single brand is required | Match verified catalog brands exactly, ignoring case. Exclude verified mismatches. Keep missing or conflicting brands in a separate pending group and out of shopping recommendations. Recheck candidates when the brand changes or is cleared. |
| Budget increases | Recheck eliminations affected by the budget. |
| Screen size stays fixed | Retain eliminations with a current verified screen-size failure. |
| A hard condition stays unresolved | Keep the candidate pending until evidence supports a decision. |
| User undoes a preference elimination | Restore the previous valid state, subject to active hard conditions, and retain both events. |

Python applies authoritative transitions using the confirmed brief and [evidence](evidence.md). The agent helps surface trade-offs for the user. Verify the transitions in [acceptance](../acceptance.md).

[^proposal]: DeciMate Project Proposal, slides 4–7.
