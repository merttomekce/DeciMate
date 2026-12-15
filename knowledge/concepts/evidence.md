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

## Second-hand offers

The DeciMate implementation extends the proposal with a shared SQLite catalog. Resale adapts the camera, gallery and editable draft interaction from Hackathon-26's AISellModal. The old fixed example response is replaced by one optional vision request through the active [model session](model-sessions.md). The browser reduces the image before sending it. The server validates and re-encodes it without EXIF. Only explicit publication stores a photo and offer. Price and condition come from the seller.

Discovery checks the confirmed category and price bounds against the latest 200 qualifying listings from other accounts, ignoring administrator test runs. It ranks by matching words and then asking price, taking up to six per lookup. Connected follow-ups check again for new matches. Internal IDs keep each used offer separate from the same retail model. The relative listing link, observation time and asking price document what was advertised. Seller descriptions, condition, specifications and model identity remain claims. Required specifications without verified evidence stay pending. No buyer or provider credentials appear in the catalog.

Only the seller may withdraw a listing. Withdrawal removes the catalog entry and photo. Prior research retains its saved evidence and identifies the unavailable offer on the next load. The model context omits withdrawn offers. The first version supports DeciMate's five searchable electronics categories and one photo per listing.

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
