---
type: Playbook
title: Run review theme synthesis
description: Generate and inspect exact-model review findings with SQLite citations.
status: draft
---
# Run review theme synthesis

Confirm a television brief and run the demo. In the FastAPI docs, open `GET /api/research/{research_id}/review-summary`. Supply the saved research ID and `model_code=VISTA-55`. The default `method=fixture` uses deterministic labels for the synthetic review texts. The setup theme has two positive reviews. Each side of a theme includes a short Turkish summary, its distinct review count, and full SQLite passage citations. A side with no evidence has a null summary and an empty citation list.

For generative synthesis, start a local chat model that accepts OpenAI-compatible chat completions. Set the following environment variables before starting the DeciMate API and select `method=model`. Use the model identifier served by that endpoint.

```sh
export DECIMATE_REVIEW_BASE_URL=http://127.0.0.1:1234/v1
export DECIMATE_REVIEW_MODEL=your-local-chat-model
```

The model receives numbered passages from the full exact-model review corpus of the selected research session. It groups topics, summarizes favorable and unfavorable experiences, and supplies supporting numbers. Python resolves those numbers to persisted citations and computes counts. A summary with an unknown passage reference fails validation. Citation validation checks membership. Evaluating whether a generated sentence is supported by its citation requires a semantic quality check with the selected model.

Each review needs a review-specific source URL. The latest observation for each URL contributes to the summary. Two paragraphs from one review count once per theme. A review giving both viewpoints can appear on both sides and still counts once in the theme total. A count of one is a single observation. A count of two or more indicates multiple distinct review URLs.

The endpoint computes the summary on request. The local chat endpoint receives review text when model mode is requested. The current adapter supports keyless local services. The HiFiBerry adapter supplies live review passages. The shared UI is a subsequent milestone.

## Import a product page

Use `POST /api/research/{id}/candidates/{candidate_id}/review-pages` in the signed-in or guest workspace that owns the confirmed research. Supply the product URL in `url` and the captured page HTML in `html`. The first importer reads embedded JSON-LD Product records with nested Review entries or references in a top-level graph. It matches model, MPN or SKU in that order, requires a review-specific URL or fragment, and stores the review body with the import time and manual provenance. A 422 response indicates missing usable reviews or conflicting texts sharing a citation URL. Inspect the result with the model-scoped passages endpoint. Select model mode to synthesize imported reviews.

The initial API test uses a synthetic HTML page with two variants. This captured-page path supports static JSON-LD. The HiFiBerry integration below uses its public JSON endpoints.

## Fetch live HiFiBerry reviews

The first live adapter reads the manufacturer's public WooCommerce Store API. It uses the store SKU as the candidate model code for simple products. The backend requires curl on PATH. Requests use the fixed HiFiBerry HTTPS host, read at most five reviews, and check each review against its individual WordPress comment record. Each read has an eight-second timeout and a one-megabyte limit.

Confirm a brief, create or select an exact-SKU candidate and call `POST /api/research/{id}/candidates/{candidate_id}/review-sources/hifiberry?product_id=11146` in its owner's workspace. For this product use `dacplus-phone`. Read the resulting passages and their live provenance through the existing passages endpoint. Refresh repeats the source observation. Review synthesis uses the most recent observation per individual citation URL. A mismatch or empty verified result returns 422, an unavailable upstream returns 502, and a concurrent session edit returns 409. Only a complete collection is persisted.

See the [live verification](../evaluations/2026-12-03-hifiberry-reviews.md).

## Inspect sources in Compare

In a saved research session, open Compare and select up to three candidates. In the User reviews row, expand the supporting reviews under a positive or negative finding. Each citation shows its passage, exact model, check time and either an external source link or a synthetic review label. The current comparison URL preserves the selected candidates across a reload.

All saved reviews exposes the latest observation per review URL. When a local review model is unavailable, the original live reviews and source links remain accessible. The desktop and mobile walkthrough is recorded in the [comparison verification](../evaluations/2026-12-03-comparison-reviews.md).
