---
type: Playbook
title: Run semantic passage retrieval
description: Set up the optional CPU embedding runtime and reproduce the local comparison.
status: draft
---
# Run semantic passage retrieval

From the backend directory, use the project's Python 3.13 environment. Install the optional packages and download the two artifacts from the pinned [Qwen ONNX conversion](https://huggingface.co/onnx-community/Qwen3-Embedding-0.6B-ONNX/tree/c25a394dd583836952667c12f008335071b3f43d). The model file is approximately 872 MiB. Keep the weights outside Git.

```sh
uv sync --locked
uv pip install -r requirements-semantic.txt
export DECIMATE_EMBEDDING_DIR="$PWD/data/models/qwen3-embedding-q4"
mkdir -p "$DECIMATE_EMBEDDING_DIR"
model_base=https://huggingface.co/onnx-community/Qwen3-Embedding-0.6B-ONNX/resolve/c25a394dd583836952667c12f008335071b3f43d
curl -fL "$model_base/onnx/model_q4.onnx" -o "$DECIMATE_EMBEDDING_DIR/model_q4.onnx"
curl -fL "$model_base/tokenizer.json" -o "$DECIMATE_EMBEDDING_DIR/tokenizer.json"
.venv/bin/python -m evaluations.run_retrieval
.venv/bin/python -m evaluations.run_retrieval --semantic-model-dir "$DECIMATE_EMBEDDING_DIR"
.venv/bin/python -m uvicorn decimate_api.main:app --host 127.0.0.1 --port 8000
```

Once a confirmed research session contains attributable passages, use `GET /api/research/{id}/passages/search` with `method=semantic`, the exact `model_code`, and `q`. Omitting the method selects BM25. Semantic mode requires the configured model directory at startup.

The shared `EvidenceRetriever` now applies owner, exact model, candidate, source-kind, timestamp and optional latest-source filters before BM25 or semantic ranking. The review preference specialist, price and screen specialists, passage search API, connected shopping chat and decision explanation consume this same service. Chat and explanation receive bounded review, offer and specification excerpts with passage IDs and source URLs. The price and screen specialists conservatively parse a single explicit number with a unit from live passages and save it as **unverified** evidence linked to the passage ID. Retrieval does not verify a retailer's claim or change the Python compatibility result. A verified observation still requires the established source validation path.

Connected chat accepts `source_ids` from the model and resolves them only against the retrieved passages in that request. Unknown IDs fail the reply; recognized IDs add their source URLs to the visible answer. This verifies citation identity, not every factual assertion in the generated prose.

Run `python -m evaluations.run_retrieval --corpus evaluations/evidence_questions.json` for the additional offer and specification corpus. On 2026-12-17 its six BM25 exact-citation checks matched 6/6. The corpus is synthetic; a live-source run remains necessary to measure real-world retrieval quality.

Qwen3-Embedding-0.6B runs through ONNX Runtime on CPU. Each input is truncated to 2,048 tokens. Last-token pooling yields a normalized 1,024-dimensional vector. Only the query receives a retrieval instruction. The local Qdrant client builds a process-local cosine index on demand from SQLite. Points carry research, model and passage identifiers. Results are resolved to the current SQLite passages for that research and model. Restarting the API rebuilds the index on the next query. This design targets the bounded local demo.

## Data handoff

SQLite retains immutable observations in `rag_document` and `rag_passage`. Confirmed candidates with an exact model code, an evidence quote, source URL and timezone-aware check time are indexed on save. The first startup also backfills eligible saved snapshots and copies the earlier shared-database passage tables when present. Citations identify observations and may include historical prices. Decision rules continue to govern verification and freshness.

For scraper reviews, pass `sources=[(candidate.id, document)]` to the existing owner- and revision-checked `ResearchStore.save`. Each `SourceDocument` carries the exact model code, individual source URL, source kind, provenance mode, check time and original text. A stale revision or invalid candidate/model pair cannot partially write passages. Both retrieval endpoints use the authenticated workspace owner. Use `kind=review` on search to exclude price and specification sources.

The [frozen evaluation corpus](../../backend/evaluations/tv_reviews.json) contains ten Turkish questions. On 2026-12-06 BM25 matched seven expected citation sets and Qwen with a 0.55 cosine cutoff matched eight. Both missed the two paraphrases. The real semantic API smoke test used the locally installed Q4 model and verified the returned citation against the SQLite record.

## Shared database and review synthesis

SQLite keeps brief confirmations in `brief_revision` and the most recently saved candidate and evidence records by ID in `research_candidate` and `research_evidence`. The research snapshot remains authoritative for current membership. Writes share the research revision transaction with passage indexing. Startup backfills missing tables from saved snapshots. Discovery quotes for dated, attributable scraper attributes are indexed alongside numeric evidence.

Use `GET /api/research/{id}/review-summary?model_code=VISTA-55` after confirming and running the demo TV catalog. Each finding contains its contributing SQLite passages and distinct review count. For individually linked JSON-LD reviews, submit the page URL and HTML to `POST /api/research/{id}/candidates/{candidate_id}/review-pages`. To summarize manual or live reviews, configure an OpenAI-compatible local review endpoint with `DECIMATE_REVIEW_BASE_URL` and `DECIMATE_REVIEW_MODEL` before starting the API, then request `method=model`. This adapter uses its own backend configuration independently of the browser model session.

## Preference findings in decision analysis

POST `/api/agent-model/research/{id}/analysis` runs the default experiences specialist for eligible candidates in confirmed model research. For each preference and use case it retrieves up to three review passages from that candidate's exact model and research owner. It uses Qwen when configured and BM25 otherwise. For each review URL only the latest observation is eligible. Fixture and future-dated reviews are excluded. The connected browser session's model selects verbatim excerpts. The API resolves passage IDs, source URLs and timestamps from SQLite and rejects unknown indices or invented quotes. A completed run lists uncovered candidate/preference pairs in `missing_review_evidence`. A provider failure yields an unavailable specialist. Explicit team-supplied specialists take precedence. The general theme summary endpoint remains separate.

### Scraper developer handoff

After matching a listing to an exact candidate model, construct one `SourceDocument` per individually citable review. Use `kind="review"`, `mode="live"`, the review's own permalink or anchored URL, the exact model code, the timezone-aware observation time and the original review body. Skip reviews that have only a listing URL, lack identity, or belong to another variant. Pass `sources=[(candidate.id, document), ...]` to the same `ResearchStore.save(research, revision, owner, sources=sources)` that saves the discovery update. On stale revision, reload and re-match before retrying. The integration test in `backend/tests/test_agent_integration.py` exercises this boundary with controlled scraper data. Retail adapters still need to supply the records.

### Evaluation and live check

On the 16-question synthetic Turkish corpus, exact citation sets at three matched 12/16 with BM25 and 13/16 with Qwen. Both matched 5/6 preference queries, including the nighttime film query. Both missed the solo assembly preference and both dedicated paraphrases. These are retrieval results on a small fixed corpus. The automated decision-flow test separately verifies session routing, missing evidence and rejection of fabricated citations.

For a live Gemini check, run `python -m evaluations.run_review_flow` from the backend environment. It uses a temporary database, an interactive hidden key prompt, one connection test and a preference analysis of a synthetic review. Success requires a Gemini quote linked to the expected stored passage.
