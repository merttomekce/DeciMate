---
type: Evaluation
title: Turkish review retrieval comparison
description: Measured BM25 and Qwen with Qdrant on ten synthetic Turkish review questions.
status: draft
---
# Turkish review retrieval comparison

On 2026-12-02 both methods ran on the same six synthetic reviews, seven passages and ten [labeled questions](../acceptance.md#turkish-review-retrieval-benchmark). The cutoff was three passages and the metric required exact agreement with the expected citation set. The first semantic run used Q4 ONNX weights and a cosine threshold of 0.55 chosen before scoring. Ranking order within the correct set does not affect the metric.

| Question group | BM25 | Qwen + local Qdrant |
| --- | ---: | ---: |
| Literal | 2/2 | 2/2 |
| Paraphrase | 0/2 | 0/2 |
| Conflicting viewpoints | 2/2 | 2/2 |
| Evidence only on the other variant | 2/2 | 2/2 |
| Missing information | 1/2 | 2/2 |
| Total | 7/10 | 8/10 |

For “Ekran kaç Hz?” semantic search returned an empty set. BM25 returned the room-fit passage. Both methods returned empty sets for “Loş görüntülerde detay seçilebiliyor mu?” and “Dar bir odaya sığar mı?” despite relevant passages. This small fixture measures agreement with draft labels. Selecting a production threshold requires separate calibration and held-out questions.

An API smoke test on a temporary SQLite database confirmed that the dark-scene query returned the original VISTA-55 passage with its provenance, returned an empty set for VISTA-50 and returned the identical citation after rebuilding the application and its index. All eight existing backend tests passed. See the [reproduction playbook](../playbooks/semantic-retrieval.md).
