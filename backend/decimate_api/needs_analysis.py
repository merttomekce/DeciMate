import re

from .budget_intent import BudgetIntent, normalized, read_budget
from .research_models import MAX_NEEDS_TURNS, Brief, NeedsAnswer, NeedsField, NeedsReading, NeedsTurn, Research

_ANY_SCREEN = re.compile(r"\b(?:any screen size|any size|no minimum|ekran boyutu önemli değil|boyut fark etmez|her boyut)\b")


def next_question(research: Research) -> tuple[NeedsField | None, str | None]:
    brief = research.brief
    answers = {turn.field: turn for turn in research.needs_turns}
    budget_turn = answers.get("budget")
    screen_turn = answers.get("screen")
    no_ceiling = (
        budget_turn.answer is None or read_budget(budget_turn.answer, reply=True).no_maximum
        if budget_turn else read_budget(research.request).no_maximum
    )
    any_screen = (
        screen_turn.answer is None or bool(_ANY_SCREEN.search(normalized(screen_turn.answer)))
        if screen_turn else bool(_ANY_SCREEN.search(normalized(research.request)))
    )
    if brief.category == "other":
        return "category", (
            "Which product should I look for? A TV or a laptop, for example."
            if "category" in answers else "What kind of product are you looking for?"
        )
    if research.budget_clarification or (brief.budget_try is None and not no_ceiling):
        if brief.min_budget_try is not None:
            floor = f"{brief.min_budget_try:,} TL"
            if research.budget_clarification:
                return "budget", f"The maximum needs to be at least your {floor} minimum. What maximum should I use?"
            return "budget", f"I have {floor} as your minimum. What is the most you want to spend?"
        if research.budget_clarification or budget_turn:
            return "budget", "What upper price should I use? You can enter an amount in TL or choose No maximum."
        return "budget", "What is the most you want to spend in TL?"
    if brief.category in ("television", "monitor") and brief.min_screen_inches is None and not any_screen:
        return "screen", (
            "What is the smallest screen you would consider in inches, or is any size fine?"
            if screen_turn else "Do you need a minimum screen size?"
        )
    return None, None


def budget_reading(extracted: Brief, intent: BudgetIntent) -> Brief:
    floor, ceiling = extracted.min_budget_try, extracted.budget_try
    preferences = extracted.preferences
    if intent.floor is not None or intent.ceiling is not None or intent.target is not None or intent.no_maximum or intent.ambiguous:
        floor, ceiling = intent.floor, intent.ceiling
    if intent.target is not None:
        label = f"Prefer a price around {intent.target:,} TL"
        preferences = list(dict.fromkeys([label, *preferences]))[:12]
    return extracted.model_copy(update={"min_budget_try": floor, "budget_try": ceiling, "preferences": preferences})


def _record_reading(research: Research, extracted: Brief) -> None:
    if research.test:
        research.needs_readings.append(NeedsReading(
            extracted=extracted, applied=research.brief, budget_clarification=research.budget_clarification,
        ))


def initialize_needs(research: Research) -> None:
    extracted = research.brief
    intent = read_budget(research.request)
    research.brief = budget_reading(extracted, intent)
    floor, ceiling = research.brief.min_budget_try, research.brief.budget_try
    research.budget_clarification = intent.ambiguous or (floor is not None and ceiling is not None and ceiling < floor)
    if research.budget_clarification:
        research.brief = research.brief.model_copy(update={"budget_try": None})
    field, question = next_question(research)
    if field is not None:
        research.needs_field, research.follow_up = field, question
    elif research.mode == "model" and research.follow_up:
        research.needs_field = "model"
    else:
        research.follow_up = None
    _record_reading(research, extracted)


def pending_field(research: Research, payload: NeedsAnswer) -> NeedsField:
    if research.confirmed or not research.follow_up:
        raise ValueError("This draft is not waiting for a reply.")
    if payload.turn_count != len(research.needs_turns) or payload.turn_count >= MAX_NEEDS_TURNS:
        raise ValueError("The draft changed. Open the saved conversation before replying.")
    return research.needs_field or next_question(research)[0] or "model"


def record_reply(research: Research, payload: NeedsAnswer, field: NeedsField, extracted: Brief) -> None:
    question = research.follow_up
    if question is None:
        raise ValueError("This draft is not waiting for a reply.")
    original = research.brief
    intent = read_budget(payload.answer or "", reply=field == "budget")
    additions = budget_reading(extracted, intent)
    floor = additions.min_budget_try if additions.min_budget_try is not None else original.min_budget_try
    ceiling = additions.budget_try if additions.budget_try is not None else original.budget_try
    if intent.no_maximum or (payload.answer is None and field == "budget"):
        ceiling = None
    if field == "budget" or intent.ambiguous or additions.min_budget_try is not None or additions.budget_try is not None:
        research.budget_clarification = intent.ambiguous or (floor is not None and ceiling is not None and floor > ceiling)
    if research.budget_clarification:
        ceiling = None
    research.brief = Brief(
        category=original.category if original.category != "other" else additions.category,
        min_budget_try=floor, budget_try=ceiling,
        min_screen_inches=original.min_screen_inches if original.min_screen_inches is not None else additions.min_screen_inches,
        preferences=list(dict.fromkeys([*original.preferences, *additions.preferences]))[:12],
    )
    research.needs_turns.append(NeedsTurn(field=field, question=question, answer=payload.answer))
    research.needs_field, research.follow_up = next_question(research)
    _record_reading(research, extracted)
