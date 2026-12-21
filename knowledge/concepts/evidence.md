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

## Customer ratings and review questions

A live `rating` document records the observed source average, count when supplied, product URL, model and check time. Ratings and written `review` passages expire after 30 days. Neither is a verified specification. A rating is excluded from written review counts, sentiment analysis and preference evidence. The passage search API accepts `kind=rating`.

In confirmed research, the connected chat model can request `reviews` for up to three visible retail products. The backend limits retrieval to the owner, research, product and model. If no current written review exists, the tool checks enabled product sources within a shared six-request budget. It accepts matching models only. The model cannot supply arbitrary URLs. Hosted lookups use signed evidence URLs and preserve signed sources across browser model calls.

The model summarizes up to 15 distinct written review excerpts per product. A question that shares no words with the text can still retrieve the latest review for each source URL. The saved summary appears in **Customer reviews** in product details. Feature Comparison displays only the average and count in **Rating** when available. A numeric rating alone never generates a written review summary.

## Amazon Türkiye reviews

The public HTML adapter reads aggregate ratings from search cards and product pages. The total counts ratings, including those without text. Within the ranked product set, rated items get priority for the limited detail checks. The adapter reads review cards and matching Product JSON-LD. When a rated detail page has no usable text, discovery and recheck can request the first public `/product-reviews/{ASIN}` page under the same robots, rate and request limits. Access restrictions stop further review requests.

Written reviews are deduplicated and scoped to the product ASIN. A conflicting linked variant is excluded. Products with distinct Amazon identifiers stay separate even when they share a series name. The retriever excludes legacy Amazon rating and review URLs that contradict an ASIN model code. Live passages retain the source page and review anchor. Rating totals alone cannot trigger text analysis. The owner can supply rendered Amazon HTML through the existing review page import endpoint for a matching ASIN. Imported passages remain manual.

## Budget currency

Explicit foreign amounts in chat are converted to whole TRY for the existing Python comparisons. The input supports USD, EUR, GBP, CHF, CAD, AUD and JPY. The backend reads the [ECB reference feed](https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml) without sending the message and caches rates by hour. The saved summary shows the original amount, rate and observation date. If conversion fails, the conversation requests a retry or a TRY amount. Existing offers and the manual editor use TRY.

## Second-hand offers

Turkish and English purchase requests select second-hand listings, inclusive wording keeps both sources and explicit exclusions hide used offers. The source filter is separate from the budget and specifications. A connected model can return the same source choice for indirect wording in its existing response. The server checks the catalog and applies the confirmed brief.

Second Hand stores account listings in SQLite. Listings created before visibility settings and new listings are private by default. The owner can explicitly share a new listing with the marketplace when saving it. The API checks listing visibility for browsing, detail, photo, and library access. Vision drafting uses the active [model session](model-sessions.md). The browser reduces the image before sending it. The server validates and re-encodes it without EXIF. A photo and offer are stored when the user saves the listing. Price and condition come from the seller.

The Second Hand rail shows the 24 most recently viewed listings. A separate SQLite library stores viewed and saved listing IDs per account. Guests use an opaque session cookie to access their own library. The library returns only listings visible to its viewer. Withdrawal removes references from every viewer’s library. Saving a listing here leaves the conversation’s shortlist independent. Feature Comparison shows up to three saved listings and labels missing seller details.

The mode switch keeps the research composer and listing editor in memory. The shared model settings return to the active mode. Photo analysis requires a verified [photo model](model-sessions.md#photo-model-selection). Sellers can disable automatic drafting before choosing a photo. Without a verified model they can enter the listing manually or return from Settings and request a draft for an untouched photo. A changed or expired connection blocks analysis. VisionAgent records the role, status, timing, model call count and attribute count in the admin agent log. The event omits photos, listing content and credentials.

Discovery checks the confirmed category and price bounds against the latest 200 qualifying shared listings, excluding the shopper’s own offers and administrator test runs. It ranks by matching words and then asking price, taking up to six per lookup. The source selector is available after confirmation. Choosing All sources or Second Hand refreshes the catalog without adding a chat turn or calling a model. The filter persists per conversation. Sellers can manage their offers in Second Hand and My Listings. Existing private listings are hidden from other accounts’ saved recommendations and passage retrieval. Internal IDs keep each used offer separate from the same retail model. The relative listing link, observation time and asking price document what was advertised. Seller descriptions, condition, specifications and model identity remain claims. Required specifications without verified evidence stay pending. No buyer or provider credentials appear in the catalog.

Only the seller may withdraw a listing. Withdrawal removes the listing from the catalog and clears its photo and details. The server retains ownership and visibility so private listings stay hidden in older searches. Prior research can retain evidence for a previously shared offer and mark it unavailable on the next load. The model context omits withdrawn offers. The first version supports DeciMate's five searchable electronics categories and one photo per listing.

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
