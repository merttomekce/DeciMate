---
type: Data Contract
title: Research Evidence
description: Source records, offer freshness, and uncertainty.
status: draft
sources:
  - id: proposal
    resource: ../references/proposal.md
---
# Research evidence

The proposal asks for exact model identity and evidence for relevant specifications, offer terms, and review themes. It keeps source passages and check times, uses passage retrieval to support explanations, and keeps unresolved facts pending.[^proposal]

## Proposed evidence record

| Field | Purpose |
| --- | --- |
| Evidence and candidate IDs | Join a passage to the candidate and any affected decision reason. |
| Manufacturer and exact model code | Avoid mixing variants with similar retail names. |
| Source kind and URL | Distinguish manufacturer specs, seller offers, and review sources. |
| Supporting passage and structured claim | Make the claim auditable against the source. |
| Checked time | Show when the source was observed. Use it to evaluate offer freshness. |
| Verification state | Record verified, missing, or conflicting evidence with a reason. |

Offer claims should also capture seller, currency, and relevant payment terms. Flag and refresh stale offers on resume. Keep the earlier observation available to explain historic decisions. Set freshness and fetch limits during the [search provider spike](../decisions/002-search-provider.md).

[^proposal]: DeciMate Project Proposal, slides 5, 7–9.
