import re

from .research_models import MAX_NEEDS_TURNS, Brief, NeedsAnswer, NeedsField, NeedsTurn, Research

QUESTIONS: tuple[tuple[NeedsField, str], ...] = (
    ("category", "What kind of product are you looking for?"),
    ("budget", "What is the most you want to spend in TL?"),
    ("screen", "Do you need a minimum screen size?"),
)

_NO_LIMIT = re.compile(
    r"\b(?:no limit|any size|any budget|doesn.t matter|no minimum|fark etmez|sınır yok|önemli değil)\b",
    re.IGNORECASE,
)


def next_question(brief: Brief, turns: list[NeedsTurn]) -> tuple[NeedsField | None, str | None]:
    if len(turns) >= MAX_NEEDS_TURNS:
        return None, None
    missing = {
        "category": brief.category == "other",
        "budget": brief.budget_try is None,
        "screen": brief.category in ("television", "monitor") and brief.min_screen_inches is None,
    }
    skipped = {turn.field for turn in turns if turn.answer is None or _NO_LIMIT.search(turn.answer)}
    return next(((field, text) for field, text in QUESTIONS if missing[field] and field not in skipped), (None, None))


def initialize_needs(research: Research) -> None:
    field, question = next_question(research.brief, [])
    if field is not None:
        research.needs_field, research.follow_up = field, question
    elif research.mode == "model" and research.follow_up:
        research.needs_field = "model"
    else:
        research.follow_up = None


def pending_field(research: Research, payload: NeedsAnswer) -> NeedsField:
    if research.confirmed or not research.follow_up:
        raise ValueError("This draft is not waiting for a reply.")
    if payload.turn_count != len(research.needs_turns) or payload.turn_count >= MAX_NEEDS_TURNS:
        raise ValueError("The draft changed. Open the saved conversation before replying.")
    field, _ = next_question(research.brief, research.needs_turns)
    return research.needs_field or field or "model"


def merge_needs(previous: Brief, additions: Brief) -> Brief:
    return Brief(
        category=previous.category if previous.category != "other" else additions.category,
        budget_try=previous.budget_try if previous.budget_try is not None else additions.budget_try,
        min_screen_inches=(previous.min_screen_inches if previous.min_screen_inches is not None else additions.min_screen_inches),
        preferences=list(dict.fromkeys([*previous.preferences, *additions.preferences]))[:12],
    )


def record_reply(research: Research, payload: NeedsAnswer, field: NeedsField, additions: Brief) -> None:
    question = research.follow_up
    if question is None:
        raise ValueError("This draft is not waiting for a reply.")
    research.brief = merge_needs(research.brief, additions)
    research.needs_turns.append(NeedsTurn(field=field, question=question, answer=payload.answer))
    research.needs_field, research.follow_up = next_question(research.brief, research.needs_turns)
