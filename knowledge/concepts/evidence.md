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

## Product discovery

An item in a structured list needs a product type or supporting product data such as an offer or model identifier. A category name and link alone cannot establish a product. The generic HTML fallback checks for a price or an explicit product marker.

For unrecognized fields, the model returns a short mapping from observed labels to known specification keys. Each mapping is checked separately. Values come from the source, and model-assisted assignments remain inferred. Invalid output can trigger one local retry. Cloud connections make a single attempt. The [activity log](architecture.md#search-activity) distinguishes this optional step from product matching.

## Budget currency

Explicit foreign amounts in chat are converted to whole TRY for the existing Python comparisons. The input supports USD, EUR, GBP, CHF, CAD, AUD and JPY. The backend reads the [ECB reference feed](https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml) without sending the message and caches rates by hour. The saved summary shows the original amount, rate and observation date. If conversion fails, the conversation requests a retry or a TRY amount. Existing offers and the manual editor use TRY.

## Second-hand offers

Turkish and English purchase requests select second-hand listings, inclusive wording keeps both sources and explicit exclusions hide used offers. The source filter is separate from the budget and specifications. A connected model can return the same source choice for indirect wording in its existing response. The server checks the catalog and applies the confirmed brief.

The DeciMate implementation extends the proposal with a shared SQLite catalog. Second Hand adapts the camera, gallery and editable draft interaction from Hackathon-26's AISellModal. The old fixed example response is replaced by one optional vision request through the active [model session](model-sessions.md). The browser reduces the image before sending it. The server validates and re-encodes it without EXIF. Only explicit publication stores a photo and offer. Price and condition come from the seller.

The Second Hand rail shows the 24 most recently viewed listings. A separate SQLite library stores viewed and saved listing IDs per account. Guests use an opaque session cookie to access their own library. Only published offers can appear in the library. Withdrawal removes references from every viewer’s library. Saving a listing here leaves the conversation’s shortlist independent. Feature Comparison shows up to three saved listings and labels missing seller details.

The mode switch keeps the research composer and listing editor in memory. The shared model settings return to the active mode. Photo analysis requires a verified [photo model](model-sessions.md#photo-model-selection). Sellers can disable automatic drafting before choosing a photo. Without a verified model they can enter the listing manually or return from Settings and request a draft for an untouched photo. A changed or expired connection blocks analysis. VisionAgent records the role, status, timing, model call count and attribute count in the admin agent log. The event omits photos, listing content and credentials.

Discovery checks the confirmed category and price bounds against the latest 200 qualifying listings, excluding the shopper’s own published offers, ignoring administrator test runs. It ranks by matching words and then asking price, taking up to six per lookup. The source selector is available after confirmation. Choosing All sources or Second Hand refreshes the catalog without adding a chat turn or calling a model. The filter persists per conversation. Sellers can manage their offers in Second Hand and My Listings. Previously saved own offers are excluded from active search results and shortlist counts. Internal IDs keep each used offer separate from the same retail model. The relative listing link, observation time and asking price document what was advertised. Seller descriptions, condition, specifications and model identity remain claims. Required specifications without verified evidence stay pending. No buyer or provider credentials appear in the catalog.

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
