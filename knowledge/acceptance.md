---
type: Acceptance Plan
title: Prototype Acceptance
description: Scenarios for checking the proposed prototype.
status: draft
sources:
  - id: proposal
    resource: references/proposal.md
---
# Prototype acceptance

These planned checks exercise the proposed flow. The [decision model](concepts/decision-model.md) and [evidence contract](concepts/evidence.md) give the details for fixture design.[^proposal]

| Check | Scenario | Expected result |
| --- | --- | --- |
| A1 · Brief gate | Enter a TV request with budget, screen-size minimum, and optional installments. Edit the draft before confirming. | No research starts before confirmation. The confirmed brief preserves must-haves and preferences. |
| A2 · Evidence audit | Check a specification and a seller offer. Introduce conflicting data for one feature. | Each verified finding links to an exact-model source and check time. The conflicting candidate stays pending. |
| A3 · Decisions | Evaluate a verified over-budget TV and ask to remove a less-preferred candidate. Undo the preference decision. | The hard failure is recorded automatically. Preference removal follows user approval and can be reversed without losing history. |
| A4 · Selective reopening | Raise the budget from 30,000 to 35,000 TL while retaining the minimum screen size. | The budget-dependent result is rechecked. The screen-size failure remains recorded. A candidate with unresolved evidence remains pending. |
| A5 · Save / resume | Reload a saved shortlist with a stale offer. | The brief, map, history, evidence, and open uncertainties return. The stale offer is flagged for refresh. |
| A6 · Model session | Connect using a test credential, then disconnect or expire the session. | The backend clears the credential. The saved research remains loadable. The browser, SQLite, logs, and export contain no provider key. |
| A7 · Live prototype | Find 6–10 candidates with Turkey-focused offers for the primary scenario and include a user link. Try a second product category. | The UI shows bounded progress, retains candidate reasons, and adapts the brief to the new category. |

Record actual checks and outcomes using the [verification template](templates/verification.md).

[^proposal]: DeciMate Project Proposal, slides 4–9.

## Turkish review retrieval benchmark

The [evaluation fixture](../backend/evaluations/tv_reviews.json) freezes six synthetic reviews and seven passages across two TV variants. Four reviews reproduce the demo text. Two additional reviews introduce disagreement about mounting the feet and menu speed. The labels are draft relevance judgments for this corpus. A review can support a claim about someone's experience. It can only support a technical specification if the passage actually supplies that information.

Use the exact model's passages and retrieve up to three results. A question passes when the returned ID set equals the labeled set, ignoring order. Both supporting passages are required for disagreement. For an unsupported question, any returned passage counts as a miss. IDs in this fixture denote review and paragraph position; for example, `55-A.2` is the second paragraph of review A for the 55-inch variant.

| Turkish question | Model | Expected citations | BM25 observations |
| --- | --- | --- | --- |
| Karanlık sahnelerde ayrıntılar belirgin mi? | 55 | 55-A.2 | Exact match |
| Küçük odama uygun mu? | 50 | 50-B.1 | Exact match |
| Loş görüntülerde detay seçilebiliyor mu? | 55 | 55-A.2 | Empty |
| Dar bir odaya sığar mı? | 50 | 50-B.1 | Empty |
| Ayakları takmak konusunda kullanıcı deneyimleri nasıl? | 55 | 55-B.1, 55-C.1 | Both viewpoints |
| Menü geçişleri konusunda kullanıcı deneyimleri nasıl? | 50 | 50-A.1, 50-C.1 | Both viewpoints |
| Menü geçişleri hızlı mı? | 55 | Empty | Empty |
| Karanlık sahnelerde ayrıntılar nasıl? | 50 | Empty | Empty |
| HDMI 2.1 desteği var mı? | 55 | Empty | Empty |
| Ekran kaç Hz? | 50 | Empty | 50-B.1 describes room fit |

The observed BM25 result on 2026-12-02 was 7 exact citation sets in 10 questions. Run `python -m evaluations.run_retrieval` from the backend environment to reproduce the per-question results. The runner evaluates ranking on an already model-scoped corpus. The API tests separately exercise model filtering and citation persistence. Use the same corpus, labels, and cutoff for the semantic retrieval comparison.
