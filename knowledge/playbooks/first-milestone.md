---
type: Playbook
title: First Milestone Kickoff
description: Order of work and checks for the first fixture-backed flow.
status: draft
---
# First milestone kickoff

The first milestone connects a fixture brief, a candidate decision, and persisted state. It provides a shared integration target for the four [workstreams](../team.md).

1. Assign one primary owner to each workstream. Agree on names and required fields for the brief, candidate, decision reason, and SSE progress events.
2. Agree on a synthetic TV fixture with a 30,000 TL budget, a 50-inch minimum, and installments as a preference. Include one verified hard failure, one unresolved specification, and one viable candidate.
3. Set up the React and FastAPI projects. The API owner wires SQLite save and load. The UI owner connects brief confirmation and candidate rendering. The remaining workstreams prepare evidence and model fixtures.
4. Run the combined flow. Confirm the brief, render the candidate states and reasons, reload, and recover the same research record. Keep fixture evidence traceable by ID.
5. Record the run with the [verification template](../templates/verification.md). Update [current state](../current.md) with what passed and what still needs work.

Use [acceptance checks A1 and A5](../acceptance.md) to guide the first demo. Carry the remaining scenarios into the [roadmap milestones](../roadmap.md).
