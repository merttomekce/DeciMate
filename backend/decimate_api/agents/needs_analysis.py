"""Needs Analysis Agent.

Extracts requirements, finds missing information and produces follow-up questions. It
uses the connected LLM when there is one and the deterministic extractor otherwise (or
when the LLM fails). Whatever the LLM returns is validated before it can touch state:

* the schema is enforced with Pydantic,
* a requirement must quote the user's own words; one that does not is demoted to an
  *inferred preference* instead of becoming a mandatory constraint.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from ..domain.categories import CANONICAL_HINTS, profile_for
from ..domain.enums import Operator, RequirementKind
from ..domain.extraction import Extraction, RequirementDraft, extract_requirements
from ..domain.normalization import fold, snake
from ..llm.base import LLMClient, LLMError, LLMUnavailable

log = logging.getLogger(__name__)

SYSTEM = """You are the Needs Analysis Agent of a purchase-decision assistant.
Extract what the user wants to buy from the conversation. Do not invent anything.

Rules:
- category: a short lowercase product category (e.g. tv, laptop, headphones, vacuum cleaner).
- usage: short tags for how it will be used.
- requirements: each has attribute (snake_case; prefer these known keys when they fit: {hints}),
  label, kind, operator (lte|gte|lt|gt|eq|neq|includes|one_of|is_true), value, unit, rationale, quote.
- kind = "hard" ONLY for mandatory conditions the user stated as necessary or as a hard limit
  (maximum budget, minimum size, 'must', 'need', 'at least'). Wishes and nice-to-haves are "preference".
- Price is attribute price_try, in Turkish Lira, operator lte for a budget.
- quote MUST be copied verbatim from the user's text. If you infer something the user did not
  say, set quote to null and kind to "preference".
- no_preference_slots: ids of questions the user explicitly dismissed ('no preference', 'don't care')."""


class _LLMReq(BaseModel):
    attribute: str
    label: str = ""
    kind: RequirementKind = RequirementKind.PREFERENCE
    operator: Operator
    value: object = None
    unit: str | None = None
    rationale: str = ""
    quote: str | None = None


class _LLMExtraction(BaseModel):
    category: str | None = None
    usage: list[str] = Field(default_factory=list)
    requirements: list[_LLMReq] = Field(default_factory=list)
    no_preference_slots: list[str] = Field(default_factory=list)


class _Question(BaseModel):
    slot: str
    question: str
    importance: int = 50


class _Questions(BaseModel):
    questions: list[_Question] = Field(default_factory=list)


@dataclass
class AnalysisResult:
    extraction: Extraction
    mode: str  # "llm" | "rules"
    warnings: list[str] = field(default_factory=list)


def _sanitize(drafts: list[_LLMReq], user_text: str) -> list[RequirementDraft]:
    haystack = re.sub(r"\s+", " ", fold(user_text))
    out: list[RequirementDraft] = []
    for r in drafts:
        attr = snake(r.attribute)
        if not attr or r.value is None and r.operator != Operator.IS_TRUE:
            continue
        kind, source, quote = r.kind, "llm", r.quote
        if quote:
            q = re.sub(r"\s+", " ", fold(quote))
            if q and q not in haystack:
                quote = None
        if not quote:
            kind, source = RequirementKind.PREFERENCE, "inferred"  # unverifiable -> never mandatory
        value = True if r.operator == Operator.IS_TRUE else r.value
        out.append(RequirementDraft(attribute=attr, label=r.label or attr, kind=kind, operator=r.operator, value=value, unit=r.unit, rationale=r.rationale, source=source, quote=quote))
    return out


class NeedsAnalysisAgent:
    def __init__(self, llm: LLMClient | None) -> None:
        self.llm = llm

    async def analyze(self, history: list[tuple[str, str]], message: str, category: str | None) -> AnalysisResult:
        rules = extract_requirements(message, category)
        if self.llm is None:
            return AnalysisResult(rules, "rules")
        convo = "\n".join(f"{role}: {text}" for role, text in history[-12:])
        hints = ", ".join(CANONICAL_HINTS.get(profile_for(category).name, ["price_try"]))
        try:
            out = await self.llm.complete_json(SYSTEM.format(hints=hints), f"Conversation so far:\n{convo}\n\nLatest user message:\n{message}\n\nKnown category: {category}", _LLMExtraction)
        except (LLMError, LLMUnavailable) as exc:
            log.warning("Needs analysis fell back to rules: %s", exc)
            return AnalysisResult(rules, "rules", [f"LLM extraction failed, used rule-based extraction: {exc}"])
        drafts = _sanitize(out.requirements, message)
        merged = {(d.attribute, d.operator.value): d for d in rules.requirements}
        merged.update({(d.attribute, d.operator.value): d for d in drafts})  # LLM wins on overlap
        return AnalysisResult(
            Extraction(category=(out.category or rules.category), usage=list(dict.fromkeys([*out.usage, *rules.usage])), requirements=list(merged.values()), no_preference_slots=out.no_preference_slots),
            "llm",
        )

    async def extra_questions(self, category: str | None, usage: list[str], known: list[str], limit: int) -> list[_Question]:
        """Category-specific questions for categories without a built-in profile."""
        if self.llm is None or limit <= 0:
            return []
        try:
            out = await self.llm.complete_json(
                "You help a buyer decide what to buy. Propose the questions that would MOST change which products are suitable. "
                "Skip anything already known. slot is a short snake_case id. importance 1-100. At most %d questions." % limit,
                f"Category: {category}\nUsage: {usage}\nAlready known attributes: {known}", _Questions)
        except (LLMError, LLMUnavailable) as exc:
            log.warning("Extra question generation failed: %s", exc)
            return []
        return [q for q in out.questions if q.question.strip()][:limit]
