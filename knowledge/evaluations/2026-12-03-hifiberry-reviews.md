---
type: Evaluation
title: Live HiFiBerry review import
description: End-to-end verification of exact-SKU review collection and refresh behavior.
status: draft
---
# Live HiFiBerry review import

On 2026-12-03 a local FastAPI test client created a confirmed brief and a candidate in a temporary SQLite database, then called the live adapter twice. Both calls returned HTTP 200 with one review. The product record identified a simple product, ID 11146, SKU `dacplus-phone`, with no variants. The product-specific review list and comment 59202 agreed on product identity, comment ID, and normalized review text. The adapter collected an existing historical review; its check time records retrieval time. [Product record](https://www.hifiberry.com/wp-json/wc/store/v1/products/11146) · [Individual review](https://www.hifiberry.com/wp-json/wp/v2/comments/59202)

After reopening the database, the passages endpoint returned two live observations. The review summary counting logic reported one distinct review. This run exercised acquisition and persistence with real network responses. No generative model was invoked. Synthetic negative cases cover wrong variants, mismatched comment text, and different parent product IDs.
