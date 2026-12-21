import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel

from .budget_intent import normalized
from .product_needs import attribute_key, attribute_match, need_text
from .research_models import (
    AttributeEvidence, Brief, Candidate, Constraint, Evidence, EvidenceField, Requirement, RequirementEvaluation, now,
)
from .scraping.attributes import canonical_attribute_key, normalize_attribute_value, parse_bool_text

PRICE_MAX_AGE = timedelta(days=1)


class ConstraintCheck(BaseModel):
    constraint: Constraint
    outcome: Literal["pass", "fail", "pending"]
    reason: str
    evidence_ids: list[str]
    requirement: str | None = None


class CompatibilityAssessment(BaseModel):
    candidate_id: str
    status: Literal["eligible", "incompatible", "pending"]
    checks: list[ConstraintCheck]


@dataclass(frozen=True)
class Observation:
    value: int | float | None
    evidence_ids: tuple[str, ...]
    issue: str = ""


def _valid_source(item: Evidence) -> bool:
    if item.mode == "fixture":
        return True
    if item.mode == "live" and item.source_id and item.source_id.startswith("secondhand-"):
        return item.source_url == "/secondhand?listing=" + item.source_id.removeprefix("secondhand-")
    try:
        url = urlsplit(item.source_url or "")
        return url.scheme in ("http", "https") and bool(url.hostname)
    except ValueError:
        return False


def _attribute_observations(need: Requirement, candidate: Candidate) -> list[AttributeEvidence]:
    want_basic = attribute_key(need.name)
    want_canon = canonical_attribute_key(need.name)
    return [
        fact for fact in candidate.attributes
        if attribute_key(fact.name) == want_basic
        or (want_canon is not None and (fact.key == want_canon or canonical_attribute_key(fact.name) == want_canon))
    ]


def _match_fact_value(need: Requirement, observed_value: str) -> bool | None:
    direct = attribute_match(need, observed_value)
    canon = canonical_attribute_key(need.name)
    if direct is True:
        return True
    # Try normalized scalar comparison when raw strings differ in unit formatting (e.g., 1600 g vs 1.6 kg)
    if direct is None and canon:
        _, exp_scalar, exp_unit = normalize_attribute_value(canon, need.value)
        _, obs_scalar, obs_unit = normalize_attribute_value(canon, observed_value)
        if isinstance(exp_scalar, float) and isinstance(obs_scalar, float) and exp_unit == obs_unit:
            if need.comparison == "at_most":
                return obs_scalar <= exp_scalar
            if need.comparison == "at_least":
                return obs_scalar >= exp_scalar
            return obs_scalar == exp_scalar
        if need.comparison == "match":
            exp_bool = parse_bool_text(need.value)
            if canon == "hdmi_2_1" and "2.1" in need.value:
                exp_bool = True
            obs_bool = parse_bool_text(observed_value)
            if canon == "hdmi_2_1" and "2.1" in observed_value:
                obs_bool = True
            if exp_bool is not None and obs_bool is not None:
                return exp_bool == obs_bool
    if direct is False and need.comparison == "match" and canon in (
        "processor", "gpu", "panel_type", "resolution", "operating_system", "hdr",
        "connectivity", "display", "camera", "comfort",
        "switch_type", "keyboard_layout", "finish", "coverage", "skin_type",
        "product_form", "ingredients", "skin_concerns", "shade", "color",
    ):
        want = " ".join(normalized(need.value).split())
        have = " ".join(normalized(observed_value).split())
        if want and have and want in have:
            return True
    return direct


def _requirement_check(need: Requirement, candidate: Candidate) -> ConstraintCheck:
    facts = _attribute_observations(need, candidate)
    label = need_text(need)
    verified = [fact for fact in facts if fact.verification == "verified"]
    brand_conflict = attribute_key(need.name) == "brand" and len({normalized(f.value) for f in verified}) > 1
    if brand_conflict or any(fact.verification == "conflicting" for fact in facts):
        return ConstraintCheck(
            constraint="requirements", requirement=need.name, outcome="pending",
            reason=f"{label} has conflicting evidence across sources.",
            evidence_ids=[fact.id for fact in facts],
        )
    outcomes = {_match_fact_value(need, fact.value) for fact in verified}
    observed = ", ".join(dict.fromkeys(fact.value for fact in verified))
    outcome: Literal["pass", "fail", "pending"]
    if len(verified) > 1 and (len(outcomes) > 1 or outcomes == {None} and len({normalized(f.value) for f in verified}) > 1):
        outcome, reason = "pending", f"{label} has conflicting source values ({observed})."
    elif outcomes == {True}:
        outcome, reason = "pass", f"Verified value {observed} meets {label}."
    elif outcomes == {False}:
        outcome, reason = "fail", f"Verified value {observed} does not meet {label}."
    elif not verified and facts:
        sample = ", ".join(dict.fromkeys(f"{fact.value} ({fact.verification})" for fact in facts[:2]))
        outcome, reason = "pending", f"{label} needs verified evidence (currently only {sample})."
    else:
        outcome, reason = "pending", f"{label} needs comparable, verified evidence."
    return ConstraintCheck(
        constraint="requirements", requirement=need.name, outcome=outcome, reason=reason,
        evidence_ids=[fact.id for fact in verified or facts],
    )


def build_requirement_evaluations(
    brief: Brief,
    candidate: Candidate,
    assessment: CompatibilityAssessment,
    *,
    at: datetime | None = None,
) -> list[RequirementEvaluation]:
    evaluated_at = at or now()
    url_by_id: dict[str, str] = {}
    val_by_id: dict[str, str] = {}
    for ev in candidate.evidence:
        if ev.source_url:
            url_by_id[ev.id] = ev.source_url
        if ev.value is not None:
            val_by_id[ev.id] = f"{ev.value:g} {ev.unit}".strip() if ev.unit else str(ev.value)
    for attr in candidate.attributes:
        if attr.source_url:
            url_by_id[attr.id] = attr.source_url
        val_by_id[attr.id] = attr.value

    req_by_name = {attribute_key(r.name): r for r in brief.requirements}
    results: list[RequirementEvaluation] = []
    for check in assessment.checks:
        req_name = check.requirement or ("Budget" if check.constraint == "budget" else "Screen size")
        urls = list(dict.fromkeys(url_by_id[eid] for eid in check.evidence_ids if eid in url_by_id))
        missing = check.reason if check.outcome == "pending" else None
        req_val: str | None = None
        if check.constraint == "budget":
            if brief.min_budget_try and brief.budget_try:
                req_val = f"{brief.min_budget_try:,}–{brief.budget_try:,} TL"
            elif brief.budget_try:
                req_val = f"Up to {brief.budget_try:,} TL"
            elif brief.min_budget_try:
                req_val = f"At least {brief.min_budget_try:,} TL"
        elif check.constraint == "screen" and brief.min_screen_inches:
            req_val = f"At least {brief.min_screen_inches:g} in"
        elif matched_req := req_by_name.get(attribute_key(req_name)):
            req_val = matched_req.value
        detected_vals = list(dict.fromkeys(val_by_id[eid] for eid in check.evidence_ids if eid in val_by_id))
        detected = ", ".join(detected_vals[:2]) if detected_vals else ("Unknown" if check.outcome == "pending" else None)
        results.append(RequirementEvaluation(
            requirement=req_name,
            kind="hard",
            outcome=check.outcome,
            explanation=check.reason,
            evidence_ids=list(check.evidence_ids),
            source_urls=urls,
            missing_information=missing,
            requested_value=req_val,
            detected_value=detected,
            result={"pass": "MATCH", "pending": "UNKNOWN", "fail": "CONTRADICT"}[check.outcome],
            evaluated_at=evaluated_at,
        ))
    for need in brief.requirements:
        if need.required:
            continue
        pref_check = _requirement_check(need, candidate)
        urls = list(dict.fromkeys(url_by_id[eid] for eid in pref_check.evidence_ids if eid in url_by_id))
        detected_vals = list(dict.fromkeys(val_by_id[eid] for eid in pref_check.evidence_ids if eid in val_by_id))
        results.append(RequirementEvaluation(
            requirement=need.name,
            kind="preference",
            outcome=pref_check.outcome,
            explanation=pref_check.reason,
            evidence_ids=list(pref_check.evidence_ids),
            source_urls=urls,
            missing_information=pref_check.reason if pref_check.outcome == "pending" else None,
            requested_value=need.value,
            detected_value=", ".join(detected_vals[:2]) if detected_vals else "Unknown",
            result={"pass": "MATCH", "pending": "UNKNOWN", "fail": "CONTRADICT"}[pref_check.outcome],
            evaluated_at=evaluated_at,
        ))
    return results


def matching_preferences(brief: Brief, candidate: Candidate) -> list[str]:
    matches = [
        need_text(need)[:240] for need in brief.requirements
        if not need.required and _requirement_check(need, candidate).outcome == "pass"
    ]
    supported_uses = {
        fact.value.casefold() for fact in candidate.attributes
        if attribute_key(fact.name) == "use" and fact.verification == "verified"
    }
    return [*matches, *(use for use in brief.use_cases if use.casefold() in supported_uses)]


def resolve_observation(candidate: Candidate, field: EvidenceField, *, at: datetime) -> Observation:
    observations = [item for item in candidate.evidence if item.field == field]
    non_fixture = [item for item in observations if item.mode != "fixture"]
    observations = non_fixture or observations
    usable = [
        item for item in observations
        if item.checked_at.utcoffset() is not None
        and item.checked_at <= at
        and _valid_source(item)
    ]
    label = "Price" if field == "price_try" else "Screen size"
    fresh = [item for item in usable if field != "price_try" or at - item.checked_at <= PRICE_MAX_AGE]
    verified = [
        item for item in fresh
        if item.verification == "verified" and item.value is not None
        and isfinite(item.value) and item.value > 0
    ]
    conflicting = [item for item in fresh if item.verification == "conflicting"]
    if conflicting or len({item.value for item in verified}) > 1:
        return Observation(
            None, tuple(dict.fromkeys(item.id for item in [*verified, *conflicting])),
            f"{label} evidence is conflicting.",
        )
    if verified:
        return Observation(verified[0].value, tuple(dict.fromkeys(item.id for item in verified)))
    if field == "price_try" and any(item.verification == "verified" for item in usable if item not in fresh):
        return Observation(None, tuple(item.id for item in usable), "Price is historical and needs a fresh check.")
    return Observation(None, tuple(item.id for item in observations), f"{label} needs verification.")


def _repeats_bound(need: Requirement, brief: Brief) -> bool:
    """Do not require a second feature observation for an identical structured limit."""
    name = normalized(need.name).replace("_", " ")
    value = normalized(need.value)
    if name in {"screen", "screen inches", "min screen inches", "screen size", "display size"}:
        inches = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(?:inches|inch|in|inç|"|″)?', value)
        return bool(inches and need.comparison == "at_least" and float(inches[1]) == brief.min_screen_inches)
    if name in {"budget", "budget try", "price", "price try", "min budget", "max budget"}:
        amount = re.fullmatch(r"₺?\s*(\d+(?:[,. ]\d{3})*)\s*(?:try|tl|₺)?", value)
        limit = {"at_most": brief.budget_try, "at_least": brief.min_budget_try}.get(need.comparison)
        return bool(amount and limit is not None and int(re.sub(r"\D", "", amount[1])) == limit)
    return False


def assess_compatibility(
    brief: Brief, candidate: Candidate, *, at: datetime | None = None,
) -> CompatibilityAssessment:
    at = at or now()
    checks = []
    if candidate.withdrawn:
        checks.append(ConstraintCheck(constraint="requirements", requirement="Availability", outcome="fail",
                                      reason="This second-hand listing was withdrawn.", evidence_ids=[]))
    if brief.budget_try is not None or brief.min_budget_try is not None:
        price = resolve_observation(candidate, "price_try", at=at)
        outcome: Literal["pass", "fail", "pending"]
        if price.value is None:
            outcome, reason = "pending", price.issue
        elif brief.min_budget_try is not None and price.value < brief.min_budget_try:
            outcome, reason = "fail", f"Price {price.value:,.0f} TL is below the {brief.min_budget_try:,.0f} TL minimum."
        elif brief.budget_try is not None and price.value > brief.budget_try:
            outcome, reason = "fail", f"Price {price.value:,.0f} TL exceeds the {brief.budget_try:,.0f} TL limit."
        elif brief.min_budget_try is not None and brief.budget_try is not None:
            outcome, reason = "pass", f"Price {price.value:,.0f} TL is within the {brief.min_budget_try:,.0f}–{brief.budget_try:,.0f} TL range."
        elif brief.min_budget_try is not None:
            outcome, reason = "pass", f"Price {price.value:,.0f} TL meets the {brief.min_budget_try:,.0f} TL minimum."
        else:
            outcome, reason = "pass", f"Price {price.value:,.0f} TL fits the {brief.budget_try:,.0f} TL limit."
        checks.append(ConstraintCheck(
            constraint="budget", outcome=outcome, reason=reason, evidence_ids=list(price.evidence_ids),
        ))
    if brief.min_screen_inches is not None:
        screen = resolve_observation(candidate, "screen_inches", at=at)
        if screen.value is None:
            outcome, reason = "pending", screen.issue
        elif screen.value < brief.min_screen_inches:
            outcome, reason = "fail", f"Screen {screen.value:g} in is below the {brief.min_screen_inches:g} in minimum."
        else:
            outcome, reason = "pass", f"Screen {screen.value:g} in meets the {brief.min_screen_inches:g} in minimum."
        checks.append(ConstraintCheck(
            constraint="screen", outcome=outcome, reason=reason, evidence_ids=list(screen.evidence_ids),
        ))
    checks.extend(_requirement_check(need, candidate) for need in brief.requirements
                  if need.required and not _repeats_bound(need, brief))
    outcomes = {check.outcome for check in checks}
    status = "incompatible" if "fail" in outcomes else "pending" if "pending" in outcomes else "eligible"
    return CompatibilityAssessment(candidate_id=candidate.id, status=status, checks=checks)
