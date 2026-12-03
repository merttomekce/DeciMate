---
type: Evaluation
title: Comparison review citations
description: Browser verification of source drill-down and reload in a temporary research workspace.
status: stable
---
# Comparison review citations

On 2026-12-03 an automated Chrome session used the built frontend and the FastAPI application with a temporary SQLite database. The session compared the synthetic Vista 55 with a manually added HiFiBerry candidate containing a review collected from the live adapter.

The desktop check selected both candidates, expanded the setup finding supported by two synthetic reviews, and read its saved quotation. The live review opened inline and its link target matched individual comment 59202. Reload restored both selections and the same live passage text and source URL. A 390-pixel viewport check scrolled the comparison table to the source link. The live path used the saved-review fallback without a configured generative model. No human verification was recorded.
