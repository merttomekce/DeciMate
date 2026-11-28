from __future__ import annotations

from sqlalchemy import select

from decimate_api.db.models import DecisionEvent
from decimate_api.domain.engine import Policy, RequirementSpec, evaluate
from decimate_api.domain.enums import CandidateState as S, EvidenceKind, Operator, RequirementKind, SourceType, Verdict
from decimate_api.services import brief_service, decision_service, evidence_service
from decimate_api.services.errors import DomainError
from decimate_api.services.read_models import map_consistency_errors

import pytest

from tests.conftest import add_tv, confirmed_tv, hard, pref


def events(ctx, cand):  # noqa: ANN001, ANN201
    return list(ctx.db.scalars(select(DecisionEvent).where(DecisionEvent.candidate_id == cand.id).order_by(DecisionEvent.seq)))


def req_id(ctx, r, attr):  # noqa: ANN001, ANN201
    return next(q.id for q in decision_service.active_requirements(ctx, r.id) if q.attribute == attr)


# 5 ---------------------------------------------------------------------------------
def test_verified_hard_violation_eliminates_with_reason_and_evidence(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Small TV QN50A", size=50, price=20000)
    assert c.state == S.ELIMINATED
    ev = events(ctx, c)[-1]
    assert ev.kind == "auto_eliminate" and ev.actor == "system"
    assert ev.requirement_ids == [req_id(ctx, r, "screen_size_in")]
    assert ev.evidence_ids and "Screen size" in ev.reason
    assert evidence_service.list_evidence(ctx, r.id, c.id, "screen_size_in")[0].id in ev.evidence_ids


# 6 ---------------------------------------------------------------------------------
def test_preference_mismatch_never_eliminates_automatically(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Plain LED TV XQ65L", size=65, price=25000, hdmi=False, panel="LED")
    assert c.state == S.ACTIVE
    assert [k.verdict for k in decision_service.evaluate_candidate(ctx, r, c).preference_misses] and True
    assert len(decision_service.evaluate_candidate(ctx, r, c).preference_misses) == 2


# 7 ---------------------------------------------------------------------------------
def test_insufficient_evidence_keeps_candidate_pending(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    none = add_tv(ctx, r, "No Data TV ZZ99X")
    weak = add_tv(ctx, r, "Review Only TV AB12C", size=40, price=15000, source=SourceType.REVIEW)  # would violate, but only a review says so
    assert none.state == S.PENDING and weak.state == S.PENDING
    assert not [e for e in events(ctx, weak) if e.kind == "auto_eliminate"]


def test_conflicting_reliable_evidence_stays_pending_unless_outcome_agrees(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Conflict TV CF55X", price=20000)
    for size, url in ((50, "https://a.example/x"), (60, "https://b.example/x")):
        evidence_service.add_evidence(ctx, r, c, kind=EvidenceKind.SPEC, key="screen_size_in", value=size, source_type=SourceType.MANUFACTURER, source_url=url)
    assert c.state == S.PENDING
    check = next(k for k in decision_service.evaluate_candidate(ctx, r, c).checks if k.attribute == "screen_size_in")
    assert check.verdict == Verdict.CONFLICTING
    # 54.6" vs 55": both satisfy >= 50 -> no conflict that matters
    c2 = add_tv(ctx, r, "Marketing Rounding TV MR55Q", price=20000)
    for size, url in ((54.6, "https://a.example/y"), (55, "https://b.example/y")):
        evidence_service.add_evidence(ctx, r, c2, kind=EvidenceKind.SPEC, key="screen_size_in", value=size, source_type=SourceType.MANUFACTURER, source_url=url)
    assert c2.state == S.PENDING  # 54.6 < 55 but 55 >= 55: genuinely conflicting for a 55" minimum


# 8 ---------------------------------------------------------------------------------
def test_reversing_an_elimination_preserves_history(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Good TV GT65A", size=65, price=25000, hdmi=True, panel="LED")
    rid = req_id(ctx, r, "panel_type")
    el = decision_service.user_eliminate(ctx, r, c, "I do not want LED", [rid])[0]
    assert c.state == S.ELIMINATED
    out = decision_service.reverse(ctx, r, c, el.id, "Changed my mind")
    assert c.state == S.ACTIVE
    kinds = [e.kind for e in events(ctx, c)]
    assert kinds.count("user_eliminate") == 1 and "reversal" in kinds  # original kept, new event added
    assert out[0].reverses_event_id == el.id
    assert not decision_service.latest_effective(events(ctx, c)).id == el.id
    assert map_consistency_errors(ctx, r) == []
    # re-applying: reverse the reversal restores the elimination
    decision_service.reverse(ctx, r, c, out[0].id)
    assert c.state == S.ELIMINATED


def test_cannot_reverse_older_decision_before_newer_one(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Good TV GT65B", size=65, price=25000, hdmi=True, panel="OLED")
    sl = decision_service.user_shortlist(ctx, r, c)[0]
    decision_service.user_eliminate(ctx, r, c, "found a better one")
    with pytest.raises(DomainError) as e:
        decision_service.reverse(ctx, r, c, sl.id)
    assert e.value.code == "not_latest"


def test_user_cannot_override_a_verified_hard_violation(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Small TV QN50B", size=50, price=20000)
    with pytest.raises(DomainError) as e:
        decision_service.user_reopen(ctx, r, c)
    assert e.value.code == "still_violates_hard_constraint"
    with pytest.raises(DomainError):
        decision_service.reverse(ctx, r, c, events(ctx, c)[-1].id)
    assert c.state == S.ELIMINATED


# 9 + 10 ----------------------------------------------------------------------------
def test_budget_change_reopens_only_budget_eliminated_candidates(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx, budget=30000, min_size=55)
    over_budget = add_tv(ctx, r, "Pricey TV PR65A", size=65, price=35000)
    too_small = add_tv(ctx, r, "Small TV SM50A", size=50, price=20000)
    both = add_tv(ctx, r, "Small Pricey TV SP50A", size=50, price=35000)
    fine = add_tv(ctx, r, "Fine TV FN65A", size=65, price=28000)
    assert [c.state for c in (over_budget, too_small, both, fine)] == [S.ELIMINATED, S.ELIMINATED, S.ELIMINATED, S.ACTIVE]
    budget = req_id(ctx, r, "price_try")
    before = {c.id: len(events(ctx, c)) for c in (too_small, fine)}

    brief_service.update_requirement(ctx, r, budget, {"value": 40000})

    assert over_budget.state == S.ACTIVE  # eliminated solely by budget -> reopened
    assert too_small.state == S.ELIMINATED  # unrelated -> untouched
    assert len(events(ctx, too_small)) == before[too_small.id]  # not even re-evaluated into a new event
    assert both.state == S.ELIMINATED  # budget no longer violated but screen size still is
    assert decision_service.current_basis(events(ctx, both)).requirement_ids == [req_id(ctx, r, "screen_size_in")]
    assert fine.state == S.ACTIVE and len(events(ctx, fine)) == before[fine.id]
    assert events(ctx, over_budget)[-1].kind == "auto_reopen"
    assert [e.kind for e in events(ctx, over_budget)] == ["candidate_added", "mark_pending", "auto_eliminate", "auto_reopen"]  # history kept


def test_tightening_a_requirement_eliminates_newly_violating_candidates(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx, budget=30000)
    c = add_tv(ctx, r, "Mid TV MD65A", size=65, price=28000)
    brief_service.update_requirement(ctx, r, req_id(ctx, r, "price_try"), {"value": 25000})
    assert c.state == S.ELIMINATED


def test_user_decisions_are_not_reopened_by_requirement_changes(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Ok TV OK65A", size=65, price=25000)
    decision_service.user_eliminate(ctx, r, c, "Ugly design")
    brief_service.update_requirement(ctx, r, req_id(ctx, r, "price_try"), {"value": 50000})
    assert c.state == S.ELIMINATED


def test_removing_a_requirement_reopens_what_it_alone_eliminated(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Small TV SM50C", size=50, price=20000)
    brief_service.remove_requirement(ctx, r, req_id(ctx, r, "screen_size_in"))
    assert c.state == S.ACTIVE
    removed = decision_service.latest_effective(events(ctx, c))
    assert removed.kind == "auto_reopen"


def test_no_suitable_candidate_reports_blocking_requirements(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    add_tv(ctx, r, "A TV AA50Q", size=50, price=20000)
    add_tv(ctx, r, "B TV BB50Q", size=50, price=22000)
    add_tv(ctx, r, "C TV CC65Q", size=65, price=39000)
    rep = decision_service.blockers_report(ctx, r)
    assert rep["exhausted"] and rep["suitable_candidates"] == 0
    assert rep["blockers"][0]["label"].startswith("Screen size") and rep["blockers"][0]["eliminated_candidates"] == 2
    assert set(rep["options"]) == {"change_requirements", "expand_research", "postpone_decision"}


# 12 --------------------------------------------------------------------------------
def test_price_history_is_not_presented_as_current(ctx, clock) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Priced TV PT65A", size=65, price=25000)
    assert c.state == S.ACTIVE
    clock.advance(hours=30)  # price is now historical
    ev = decision_service.evaluate_candidate(ctx, r, c)
    price = next(k for k in ev.checks if k.attribute == "price_try")
    assert price.verdict == Verdict.STALE and ev.proposed_state == S.PENDING
    first = evidence_service.list_evidence(ctx, r.id, c.id, "price_try")[0]
    assert evidence_service.evidence_dict(ctx, first)["freshness"] == "historical"
    # a stale over-budget price must not eliminate either
    c2 = add_tv(ctx, r, "Stale Pricey SP65A", size=65)
    evidence_service.add_evidence(ctx, r, c2, kind=EvidenceKind.OFFER, key="price", value=39000, source_type=SourceType.RETAILER, source_url="https://shop.example/p", retrieved_at=clock.now - __import__("datetime").timedelta(hours=48))
    assert c2.state == S.PENDING
    # refreshing adds a new record; the old one remains as history
    evidence_service.add_evidence(ctx, r, c, kind=EvidenceKind.OFFER, key="price_try", value=26000, source_type=SourceType.MANUFACTURER, source_url=first.source_url)
    assert c.state == S.ACTIVE
    prices = evidence_service.list_evidence(ctx, r.id, c.id, "price_try")
    assert len(prices) == 2 and sorted(p.value for p in prices) == [25000, 26000]


def test_pure_engine_offers_any_current_offer_within_budget(ctx, clock) -> None:  # noqa: ANN001
    from decimate_api.domain.engine import EvidenceFact

    spec = RequirementSpec(id="b", attribute="price_try", kind=RequirementKind.HARD, operator=Operator.LTE, value=30000)
    mk = lambda i, v, url: EvidenceFact(id=i, key="price_try", value=v, source_type=SourceType.RETAILER, retrieved_at=clock.now, source_url=url, kind="offer")  # noqa: E731
    ev = evaluate([spec], [mk("1", 35000, "u1"), mk("2", 29000, "u2")], Policy(), clock.now)
    assert ev.proposed_state == S.ACTIVE
    ev = evaluate([spec], [mk("1", 35000, "u1"), mk("2", 33000, "u2")], Policy(), clock.now)
    assert ev.proposed_state == S.ELIMINATED


def test_evidence_requires_provenance(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Prov TV PV65A")
    with pytest.raises(DomainError) as e:
        evidence_service.add_evidence(ctx, r, c, kind=EvidenceKind.SPEC, key="screen_size_in", value=65, source_type=SourceType.RETAILER)
    assert e.value.code == "provenance_required"


# 11 --------------------------------------------------------------------------------
def test_evidence_provenance_is_preserved_and_linked_from_decisions(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = decision_service.add_candidate(ctx, r, "Prov TV PV50A")
    e = evidence_service.add_evidence(ctx, r, c, kind=EvidenceKind.SPEC, key="Ekran Boyutu", value='50"', source_type=SourceType.MANUFACTURER,
                                      source_url="https://maker.example/pv50a", passage="Ekran Boyutu: 50 inç", source_name="Maker")
    d = evidence_service.evidence_dict(ctx, e)
    assert (d["key"], d["value"], d["source_url"], d["passage"]) == ("screen_size_in", 50.0, "https://maker.example/pv50a", "Ekran Boyutu: 50 inç")
    assert d["retrieved_at"] == ctx.now
    assert c.state == S.ELIMINATED
    assert e.id in decision_service.latest_effective(events(ctx, c)).evidence_ids


def test_agent_suggestions_only_cite_preferences_and_need_user_approval(ctx) -> None:  # noqa: ANN001
    r = confirmed_tv(ctx)
    c = add_tv(ctx, r, "Plain TV PL65A", size=65, price=25000, hdmi=False)
    hard_id, pref_id = req_id(ctx, r, "price_try"), req_id(ctx, r, "hdmi_2_1")
    assert decision_service.add_suggestion(ctx, r, c, [hard_id], "cheap trick") is None
    s = decision_service.add_suggestion(ctx, r, c, [pref_id], "No HDMI 2.1")
    assert s and c.state == S.ACTIVE  # a suggestion changes nothing
    _, evs = decision_service.resolve_suggestion(ctx, r, s.id, approve=True)
    assert c.state == S.ELIMINATED and evs[0].actor == "user" and evs[0].suggestion_id == s.id
