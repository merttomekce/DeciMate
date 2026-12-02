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

Once a TV demo has saved its passages, use `GET /api/research/{id}/passages/search` with `method=semantic`, the exact `model_code`, and `q`. Omitting the method selects BM25. Semantic mode requires the configured model directory at startup.

Qwen3-Embedding-0.6B runs through ONNX Runtime on CPU. Each input is truncated to 2,048 tokens. Last-token pooling yields a normalized 1,024-dimensional vector. Only the query receives a retrieval instruction. The local Qdrant client builds a process-local cosine index on demand from SQLite. Points carry research, model and passage identifiers. Results are resolved to the current SQLite passages for that research and model. Restarting the API rebuilds the index on the next query. This design targets the bounded local demo.

See the [first comparison](../evaluations/2026-12-02-semantic-retrieval.md) for the threshold, measured misses, and verification scope.
