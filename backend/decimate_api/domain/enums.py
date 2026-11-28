from __future__ import annotations

from enum import StrEnum


class CandidateState(StrEnum):
    ACTIVE = "active"
    PENDING = "pending"
    ELIMINATED = "eliminated"
    SHORTLISTED = "shortlisted"


class RequirementKind(StrEnum):
    HARD = "hard"
    PREFERENCE = "preference"


class Operator(StrEnum):
    LTE = "lte"
    GTE = "gte"
    LT = "lt"
    GT = "gt"
    EQ = "eq"
    NEQ = "neq"
    INCLUDES = "includes"
    ONE_OF = "one_of"
    IS_TRUE = "is_true"


class SourceType(StrEnum):
    MANUFACTURER = "manufacturer"
    RETAILER = "retailer"
    REVIEW = "review"
    USER_PROVIDED = "user_provided"
    OTHER = "other"


class EvidenceKind(StrEnum):
    SPEC = "spec"
    OFFER = "offer"  # a price at a seller, time-sensitive
    REVIEW_POINT = "review_point"
    AVAILABILITY = "availability"  # time-sensitive, informational


class Verdict(StrEnum):
    SATISFIED = "satisfied"
    VIOLATED = "violated"
    UNKNOWN = "unknown"  # no sufficiently reliable evidence
    CONFLICTING = "conflicting"  # reliable evidence disagrees on the outcome
    STALE = "stale"  # only outdated time-sensitive evidence exists


class Actor(StrEnum):
    SYSTEM = "system"
    USER = "user"
    AGENT = "agent"  # suggestions only; never changes state by itself


class DecisionKind(StrEnum):
    CANDIDATE_ADDED = "candidate_added"
    AUTO_ELIMINATE = "auto_eliminate"
    AUTO_REOPEN = "auto_reopen"
    RECHECK = "recheck"  # still eliminated, recorded reasons refreshed
    MARK_PENDING = "mark_pending"
    MARK_ACTIVE = "mark_active"
    USER_ELIMINATE = "user_eliminate"
    USER_SHORTLIST = "user_shortlist"
    USER_UNSHORTLIST = "user_unshortlist"
    USER_REOPEN = "user_reopen"
    REVERSAL = "reversal"


class SuggestionStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
