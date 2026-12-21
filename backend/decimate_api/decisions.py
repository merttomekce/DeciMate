from .compatibility import assess_compatibility, build_requirement_evaluations, matching_preferences
from .research_models import (
    AttributeEvidence, Brief, Candidate, CandidateStatus, Constraint, DecisionEvent, DecisionRequest,
    Evidence, EvidenceField, ManualCandidateRequest, Research, new_id, now,
)

def _latest_choice(research: Research, candidate: Candidate) -> DecisionEvent | None:
    reversed_ids = {event.reverses for event in research.history if event.reverses}
    return next((
        event for event in reversed(research.history)
        if event.candidate_id == candidate.id
        and event.kind in ("user_eliminated", "user_shortlisted", "user_matched")
        and event.id not in reversed_ids
    ), None)


def _latest_manual_status_choice(research: Research, candidate: Candidate) -> DecisionEvent | None:
    reversed_ids = {event.reverses for event in research.history if event.reverses}
    return next((
        event for event in reversed(research.history)
        if event.candidate_id == candidate.id
        and event.kind in ("user_eliminated", "user_matched")
        and event.id not in reversed_ids
    ), None)


def is_user_excluded(research: Research, candidate: Candidate) -> bool:
    if candidate.status != "eliminated":
        return False
    choice = _latest_choice(research, candidate)
    return not candidate.failed_constraints or (choice is not None and choice.kind == "user_eliminated")


def _evaluate(research: Research, candidate: Candidate) -> None:
    choice = _latest_choice(research, candidate)
    manual_status = _latest_manual_status_choice(research, candidate)
    if any(r.name == "Brand" for r in research.brief.requirements):
        _restore_catalog_brand(candidate)
    if candidate.id.startswith("disc-") and not candidate.listing_id:
        from .scraping.feature_evaluator import evaluate_product_semantics
        sem = evaluate_product_semantics(research.brief, candidate, request_text=research.request)
        new_evals = sem.evaluations
        failed_constraints = sem.failed_constraints
        pref_matches = sem.preference_matches
        auto_status: CandidateStatus = "active" if sem.candidate_status == "active" else sem.candidate_status
        auto_reason = sem.reason
    else:
        assessment = assess_compatibility(research.brief, candidate)
        failed = [check for check in assessment.checks if check.outcome == "fail"]
        pending = [check for check in assessment.checks if check.outcome == "pending"]
        if failed:
            auto_status, auto_reason = "eliminated", " ".join(check.reason for check in failed)
        elif pending:
            auto_status, auto_reason = "pending", " ".join(check.reason for check in pending)
        else:
            auto_status, auto_reason = "active", "Meets the confirmed hard conditions in the available evidence."
        failed_constraints = list(dict.fromkeys(check.constraint for check in failed))
        pref_matches = matching_preferences(research.brief, candidate)
        new_evals = build_requirement_evaluations(research.brief, candidate, assessment)

    is_shortlisted = choice is not None and choice.kind == "user_shortlisted"
    status: CandidateStatus
    if manual_status and manual_status.kind == "user_eliminated":
        status, reason = "eliminated", manual_status.reason
        manual_dec: str | None = "exclude"
    elif manual_status and manual_status.kind == "user_matched":
        status = "shortlisted" if is_shortlisted else "active"
        reason = manual_status.reason or "Confirmed as a match by you."
        manual_dec = "match"
    elif auto_status == "eliminated":
        status, reason = "eliminated", auto_reason
        manual_dec = None
    elif auto_status == "pending":
        status, reason = "pending", auto_reason
        manual_dec = None
    elif is_shortlisted:
        status, reason = "shortlisted", choice.reason
        manual_dec = None
    else:
        status, reason = "active", auto_reason
        manual_dec = None

    candidate.status = status
    candidate.failed_constraints = failed_constraints
    candidate.preference_matches = pref_matches
    candidate.reason = reason
    candidate.can_undo = choice is not None or manual_status is not None
    candidate.on_shortlist = is_shortlisted
    candidate.dismissed = manual_dec == "exclude"
    candidate.manual_decision = manual_dec  # type: ignore[assignment]
    prev_times = {
        (ev.requirement, ev.kind, ev.outcome, ev.explanation, tuple(ev.evidence_ids)): ev.evaluated_at
        for ev in candidate.evaluations
    }
    for item in new_evals:
        sig = (item.requirement, item.kind, item.outcome, item.explanation, tuple(item.evidence_ids))
        if sig in prev_times:
            item.evaluated_at = prev_times[sig]
    candidate.evaluations = new_evals


def _evidence_ids(candidate: Candidate) -> list[str]:
    return [evidence.id for evidence in candidate.evidence] + [fact.id for fact in candidate.attributes]


def _record_evaluation(research: Research, candidate: Candidate) -> None:
    previous = (candidate.status, candidate.reason)
    _evaluate(research, candidate)
    if (candidate.status, candidate.reason) != previous:
        research.history.append(DecisionEvent(
            kind="candidate_evaluated",
            reason=candidate.reason,
            candidate_id=candidate.id,
            previous_status=previous[0],
            status=candidate.status,
            evidence_ids=_evidence_ids(candidate),
        ))


def _restore_catalog_brand(candidate: Candidate) -> None:
    # Older scraped products stored the structured brand outside attributes.
    # Require the matching catalog title and an observation on that exact page.
    brand = candidate.brand
    if (not brand or not candidate.id.startswith("disc-") or candidate.listing_id
            or not candidate.product_url or candidate.product_url not in candidate.source_urls
            or not candidate.name.casefold().startswith(brand.casefold() + " ")
            or any(a.key == "brand" or a.name.casefold() in {"brand", "marka"} for a in candidate.attributes)):
        return
    source = next((a for a in [*candidate.attributes, *candidate.evidence]
                   if (not isinstance(a, Evidence) or a.mode == "live")
                   and a.source_url == candidate.product_url and a.source_id
                   and a.checked_at and a.verification == "verified"), None)
    if source:
        candidate.attributes.append(AttributeEvidence(
            id=candidate.id + "-catalog-brand", key="brand", name="Brand", value=brand,
            verification="verified", quote=candidate.name[:240], source_id=source.source_id,
            source_label=source.source_label, source_url=source.source_url, checked_at=source.checked_at,
        ))


def refresh_brand_checks(research: Research) -> None:
    """Repair old brand evaluations in memory without writing to the database on read."""
    if not research.confirmed or not any(r.name == "Brand" for r in research.brief.requirements):
        return
    for candidate in research.candidates:
        if not any(e.requirement == "Brand" and e.outcome != "pending" for e in candidate.evaluations):
            _record_evaluation(research, candidate)
    _clear_ineligible_selection(research)


def confirm_brief(research: Research, brief: Brief) -> None:
    if brief.min_budget_try is not None and brief.budget_try is not None and brief.min_budget_try > brief.budget_try:
        raise ValueError("The maximum budget must be at least the minimum.")
    if (research.researched or research.candidates) and brief.category != research.brief.category:
        raise ValueError("Start a new research session to change the product category.")
    if research.confirmed and research.brief == brief:
        research.pending_brief = None
        research.follow_up = None
        research.needs_field = None
        return
    changed: set[Constraint] = set()
    if (research.brief.min_budget_try, research.brief.budget_try) != (brief.min_budget_try, brief.budget_try):
        changed.add("budget")
        research.budget_conversion = None
    if research.brief.min_screen_inches != brief.min_screen_inches:
        changed.add("screen")
    if (research.brief.requirements, research.brief.use_cases) != (brief.requirements, brief.use_cases):
        changed.add("requirements")
    if research.researched and research.mode == "model" and research.brief != brief:
        research.refresh_pending = True
    research.history.append(DecisionEvent(
        kind="brief_changed" if research.confirmed else "brief_confirmed",
        reason="User confirmed the edited brief." if research.confirmed else "User confirmed the brief.",
        brief=brief,
    ))
    research.brief = brief
    research.brief_version += 1
    research.confirmed = True
    research.pending_brief = None
    research.follow_up = None
    research.needs_field = None
    research.budget_clarification = False
    if changed:
        for candidate in research.candidates:
            if "requirements" in changed or not candidate.failed_constraints or changed.intersection(candidate.failed_constraints):
                _record_evaluation(research, candidate)
        _clear_ineligible_selection(research)


def complete_research(
    research: Research, candidates: list[Candidate], *, source_label: str = "the synthetic demo catalog",
) -> None:
    research.candidates.extend(candidates)
    research.researched = True
    research.refresh_pending = False
    research.history.append(DecisionEvent(
        kind="research_completed",
        reason=f"Recorded {len(candidates)} candidates from {source_label}.",
    ))
    for candidate in candidates:
        _record_evaluation(research, candidate)


def enrich_known_products(research: Research, incoming: list[Candidate]) -> None:
    existing = {candidate.id: candidate for candidate in research.candidates}
    for found in incoming:
        saved = existing.get(found.id)
        if saved is None:
            continue
        facts = {fact.id: fact for fact in saved.attributes}
        for fact in found.attributes:
            if fact.id not in facts or fact.verification == "verified":
                facts[fact.id] = fact
        if list(facts.values()) != saved.attributes:
            saved.attributes = list(facts.values())
            _record_evaluation(research, saved)
    _clear_ineligible_selection(research)


def record_specialist_evidence(research: Research, candidates: list[Candidate]) -> bool:
    changed = False
    for candidate, enriched in zip(research.candidates, candidates, strict=True):
        additions = enriched.evidence[len(candidate.evidence):]
        if not additions:
            continue
        changed = True
        candidate.evidence.extend(additions)
        research.history.append(DecisionEvent(
            kind="evidence_collected", candidate_id=candidate.id,
            reason=f"Recorded {len(additions)} specialist observations.",
            evidence_ids=[item.id for item in additions],
        ))
        _record_evaluation(research, candidate)
    if changed:
        _clear_ineligible_selection(research)
    return changed


def add_candidate(research: Research, payload: ManualCandidateRequest) -> None:
    if research.mode == "model":
        raise ValueError("Use the connected model to research product sources for this session.")
    if not research.confirmed:
        raise ValueError("Confirm the brief before adding a candidate.")
    candidate_id = "manual-" + new_id()
    checked_at = now()
    observations: tuple[tuple[EvidenceField, int | float | None], ...] = (
        ("price_try", payload.price_try),
        ("screen_inches", payload.screen_inches),
    )
    candidate = Candidate(
        id=candidate_id,
        name=payload.name,
        model_code=payload.model_code,
        note=payload.note or "",
        evidence=[
            Evidence(
                id=f"{candidate_id}-{field}",
                field=field,
                value=value,
                verification=("verified" if payload.source_checked else "unverified")
                if value is not None else "unknown",
                source_label="User-supplied source",
                source_url=str(payload.source_url),
                checked_at=checked_at,
                mode="manual",
            )
            for field, value in observations
        ],
    )
    research.candidates.append(candidate)
    research.history.append(DecisionEvent(
        kind="candidate_added",
        candidate_id=candidate.id,
        reason="User added a candidate from a source link.",
        evidence_ids=_evidence_ids(candidate),
    ))
    _record_evaluation(research, candidate)


def apply_choice(research: Research, candidate: Candidate, decision: DecisionRequest) -> None:
    before = candidate.status
    if decision.action == "undo":
        choice = _latest_choice(research, candidate)
        if choice is None:
            raise ValueError("This candidate has no user decision to undo.")
        event = DecisionEvent(
            kind="decision_reversed", reason=f"Undid user decision: {choice.reason}", reverses=choice.id,
        )
    elif decision.action == "shortlist":
        if candidate.status not in ("active", "pending") or candidate.on_shortlist:
            raise ValueError("Choose an available candidate that is not already on the shortlist.")
        event = DecisionEvent(
            kind="user_shortlisted", reason=decision.reason or "User added this candidate to the shortlist.",
        )
    elif decision.action == "match":
        if candidate.status != "pending" and candidate.manual_decision != "match":
            raise ValueError("Only pending candidates can be manually moved to match.")
        if candidate.manual_decision == "match":
            raise ValueError("This candidate is already marked as a match by you.")
        event = DecisionEvent(
            kind="user_matched", reason=decision.reason or "Confirmed as a match by you.",
        )
    else:
        if candidate.status == "eliminated":
            raise ValueError("This candidate is already eliminated.")
        event = DecisionEvent(kind="user_eliminated", reason=decision.reason or "Excluded by user.")
    event.candidate_id = candidate.id
    event.previous_status = before
    event.evidence_ids = _evidence_ids(candidate)
    research.history.append(event)
    _evaluate(research, candidate)
    event.status = candidate.status
    _clear_ineligible_selection(research)


def select_candidate(research: Research, candidate: Candidate | None) -> None:
    if candidate and candidate.status not in ("active", "shortlisted"):
        raise ValueError("Choose an active or shortlisted candidate.")
    selection = candidate.id if candidate else None
    if selection == research.selection:
        return
    research.history.append(DecisionEvent(
        kind="final_selected" if candidate else "final_cleared",
        reason=f"User selected {candidate.name}." if candidate else "User cleared the final selection.",
        candidate_id=selection or research.selection,
        evidence_ids=_evidence_ids(candidate) if candidate else [],
    ))
    research.selection = selection


def _clear_ineligible_selection(research: Research) -> None:
    candidate = next((item for item in research.candidates if item.id == research.selection), None)
    if candidate and candidate.status in ("eliminated", "pending"):
        research.history.append(DecisionEvent(
            kind="final_cleared", reason=f"Cleared the final selection because {candidate.name} is {candidate.status}.",
            candidate_id=candidate.id, evidence_ids=_evidence_ids(candidate),
        ))
        research.selection = None
