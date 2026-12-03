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

The endpoint computes the summary on request. The local chat endpoint receives review text when model mode is requested. The current adapter supports keyless local services. The scraper integration and shared UI are subsequent milestones.

## Import a product page

Use `POST /api/research/{id}/candidates/{candidate_id}/review-pages` in the signed-in or guest workspace that owns the confirmed research. Supply the product URL in `url` and the captured page HTML in `html`. The first importer reads embedded JSON-LD Product records with nested Review entries or references in a top-level graph. It matches model, MPN or SKU in that order, requires a review-specific URL or fragment, and stores the review body with the import time and manual provenance. A 422 response indicates missing usable reviews or conflicting texts sharing a citation URL. Inspect the result with the model-scoped passages endpoint. Select model mode to synthesize imported reviews.

The initial API test uses a synthetic HTML page with two variants. Automatic page fetching, rendered JavaScript reviews and retailer-specific source verification remain open.
