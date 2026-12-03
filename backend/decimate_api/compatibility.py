from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel

from .research_models import Brief, Candidate, Constraint, Evidence, EvidenceField, now

PRICE_MAX_AGE = timedelta(days=1)


class ConstraintCheck(BaseModel):
    constraint: Constraint
    outcome: Literal["pass", "fail", "pending"]
    reason: str
    evidence_ids: list[str]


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
    try:
        url = urlsplit(item.source_url or "")
        return url.scheme in ("http", "https") and bool(url.hostname)
    except ValueError:
        return False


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


def assess_compatibility(
    brief: Brief, candidate: Candidate, *, at: datetime | None = None,
) -> CompatibilityAssessment:
    at = at or now()
    checks = []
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
    outcomes = {check.outcome for check in checks}
    status = "incompatible" if "fail" in outcomes else "pending" if "pending" in outcomes else "eligible"
    return CompatibilityAssessment(candidate_id=candidate.id, status=status, checks=checks)
