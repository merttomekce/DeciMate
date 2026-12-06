import re

from .budget_intent import BudgetIntent, normalized, read_budget
from .decisions import confirm_brief
from .product_needs import distinct_uses, omitted_requirements, parse_optional_needs, requirement_map
from .research_models import Brief, NeedsAnswer, NeedsField, NeedsReading, NeedsTurn, Research

_ANY_SCREEN = re.compile(r"\b(?:any screen size|any size|no minimum screen size|ekran boyutu önemli değil|boyut fark etmez|her boyut)\b")
_NO_MIN_PRICE = re.compile(r"\b(?:no minimum price|no price floor|alt fiyat sınırı yok|minimum fiyat şartı yok)\b")
_REPLACE_USE = re.compile(r"\b(?:instead|now for|yerine|artık|kullanım amacım)\b")
_BUDGET_QUESTION = re.compile(r"\b(?:budget|spend|price limit|price cap|price range|bütçe\w*|harca\w*)\b")
_ADVICE_REQUEST = re.compile(
    r"\b(?:which\b[^.!?]{0,50}\b(?:best|better|should i|recommend)|"
    r"what\b[^.!?]{0,40}\b(?:recommend|suggest)|any (?:suggestions|recommendations)|"
    r"hangisi\b|ne önerirsin|önerin var mı|hangisini\s+(?:alayım|önerirsin|seçmeliyim))\b"
)


def asks_for_advice(message: str) -> bool:
    return bool(_ADVICE_REQUEST.search(normalized(message)))


def next_question(research: Research) -> tuple[NeedsField | None, str | None]:
    brief = research.brief
    answers = {turn.field: turn for turn in research.needs_turns}
    budget_turn = answers.get("budget")
    budget_intent = read_budget(budget_turn.answer or "", reply=True) if budget_turn else read_budget(research.request)
    has_budget_guidance = (
        budget_intent.no_maximum or bool(budget_turn and budget_turn.answer is None)
        or (brief.min_budget_try is None and budget_intent.target is not None)
    )
    if brief.category == "other":
        return "category", (
            "Which product should I look for? A TV or a laptop, for example."
            if "category" in answers else "What kind of product are you looking for?"
        )
    if research.budget_clarification or (brief.budget_try is None and not has_budget_guidance):
        if brief.min_budget_try is not None:
            floor = f"{brief.min_budget_try:,} TL"
            if research.budget_clarification:
                return "budget", f"The maximum needs to be at least your {floor} minimum. What maximum should I use?"
            return "budget", f"I have {floor} as your minimum. What is the most you want to spend?"
        if research.budget_clarification or budget_turn:
            return "budget", "What upper price should I use? You can enter an amount in TL or choose No maximum."
        return "budget", "What is the most you want to spend in TL?"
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


def _optional_reading(extracted: Brief, message: str) -> Brief:
    uses, requirements = parse_optional_needs(message)
    needs = requirement_map([*requirements, *extracted.requirements])
    return extracted.model_copy(update={
        "use_cases": distinct_uses([*extracted.use_cases, *uses]),
        "requirements": list(needs.values())[:20],
    })


def _record_reading(research: Research, extracted: Brief) -> None:
    if research.test:
        research.needs_readings.append(NeedsReading(
            extracted=extracted, applied=research.brief, budget_clarification=research.budget_clarification,
        ))


def initialize_needs(research: Research, *, preserve_model_question: bool = False) -> None:
    extracted = research.brief
    intent = read_budget(research.request)
    research.brief = budget_reading(_optional_reading(extracted, research.request), intent)
    floor, ceiling = research.brief.min_budget_try, research.brief.budget_try
    research.budget_clarification = intent.ambiguous or (floor is not None and ceiling is not None and ceiling < floor)
    if research.budget_clarification:
        research.brief = research.brief.model_copy(update={"budget_try": None})
    field, question = next_question(research)
    if field is not None:
        research.needs_field, research.follow_up = field, question
    elif (
        preserve_model_question
        and research.follow_up
        and not (intent.no_maximum and _BUDGET_QUESTION.search(normalized(research.follow_up)))
        and not research.brief.requirements
        and not research.brief.use_cases
        and research.brief.min_screen_inches is None
    ):
        research.needs_field = "model"
    else:
        research.follow_up = None
    _record_reading(research, extracted)


def pending_field(research: Research, payload: NeedsAnswer, *, model_chat: bool = False) -> NeedsField:
    if not model_chat and not research.confirmed and not research.follow_up:
        raise ValueError("This draft is not waiting for a reply.")
    if payload.turn_count != len(research.needs_turns) or research.needs_exhausted:
        raise ValueError("The draft changed. Open the saved conversation before replying.")
    if payload.brief_version is not None and payload.brief_version != research.brief_version:
        raise ValueError("Your requirements changed in another tab. Reload and try again.")
    if research.confirmed and not research.follow_up and payload.answer is None:
        raise ValueError("Describe what you want to change.")
    if research.confirmed:
        return research.needs_field or "revision"
    return research.needs_field or next_question(research)[0] or "model"


def _merge(original: Brief, extracted: Brief, intent: BudgetIntent, message: str, *, clear_ceiling: bool) -> Brief:
    additions = budget_reading(_optional_reading(extracted, message), intent)
    floor = additions.min_budget_try if additions.min_budget_try is not None else original.min_budget_try
    ceiling = additions.budget_try if additions.budget_try is not None else original.budget_try
    if intent.no_maximum or clear_ceiling:
        ceiling = None
    if _NO_MIN_PRICE.search(normalized(message)):
        floor = None
    screen = additions.min_screen_inches if additions.min_screen_inches is not None else original.min_screen_inches
    if _ANY_SCREEN.search(normalized(message)):
        screen = None
    needs = requirement_map([*original.requirements, *additions.requirements])
    for key in omitted_requirements(message, original):
        needs.pop(key, None)
    replace_use = bool(additions.use_cases and _REPLACE_USE.search(normalized(message)))
    uses = additions.use_cases if replace_use else [
        *original.use_cases, *additions.use_cases,
    ]
    preferences = [*original.preferences, *additions.preferences]
    if replace_use:
        replaced = set(original.use_cases) - set(uses)
        preferences = [item for item in preferences if item not in replaced]
    return Brief(
        category=additions.category if additions.category != "other" else original.category,
        min_budget_try=floor, budget_try=ceiling, min_screen_inches=screen,
        preferences=list(dict.fromkeys(preferences))[:12],
        use_cases=distinct_uses(uses),
        requirements=list(needs.values())[:20],
    )


def _price_conflict(brief: Brief, intent: BudgetIntent) -> bool:
    return intent.ambiguous or (
        brief.min_budget_try is not None and brief.budget_try is not None and brief.min_budget_try > brief.budget_try
    )


def record_reply(
    research: Research,
    payload: NeedsAnswer,
    field: NeedsField,
    extracted: Brief,
    *,
    preserve_model_question: bool = False,
) -> None:
    question = research.follow_up
    message = payload.answer or ""
    model_question = research.follow_up if preserve_model_question else None
    intent = read_budget(message, reply=field == "budget")
    original = research.pending_brief or research.brief
    updated = _merge(original, extracted, intent, message, clear_ceiling=payload.answer is None and field == "budget")
    conflict = _price_conflict(updated, intent)
    turn = NeedsTurn(field=field, question=question, answer=payload.answer)
    research.needs_turns.append(turn)
    if research.confirmed:
        _apply_revision(research, updated, conflict, turn)
        _record_reading(research, extracted)
        return
    if field == "budget" or conflict or intent.no_maximum or intent.ceiling is not None:
        research.budget_clarification = conflict
    if research.budget_clarification:
        updated = updated.model_copy(update={"budget_try": None})
    if updated != research.brief:
        research.brief_version += 1
    research.brief = updated
    research.needs_field, research.follow_up = next_question(research)
    if (
        research.follow_up is None
        and preserve_model_question
        and model_question
        and model_question != question
        and len(research.needs_turns) < 3
        and not research.brief.requirements
        and not research.brief.use_cases
    ):
        research.needs_field = "model"
        research.follow_up = model_question
    _record_reading(research, extracted)


def record_advice(research: Research, answer: str, response: str) -> None:
    research.needs_turns.append(NeedsTurn(field="model", question=None, answer=answer, response=response))
    if research.needs_field == "revision":
        research.needs_field = None
        research.follow_up = None


def _apply_revision(research: Research, updated: Brief, conflict: bool, turn: NeedsTurn) -> None:
    if updated.category != research.brief.category and (research.researched or research.candidates):
        research.follow_up = None
        research.needs_field = None
        research.pending_brief = None
        research.budget_clarification = False
        turn.response = "Start a new research chat to shop for a different kind of product."
    elif conflict:
        research.pending_brief = updated
        research.needs_field = "budget"
        research.budget_clarification = True
        research.follow_up = "Those prices conflict. What is your maximum price, or should I leave it open?"
        if updated.min_budget_try is not None:
            research.follow_up = f"I have {updated.min_budget_try:,} TL as your minimum. What maximum should I use?"
    elif updated != research.brief:
        confirm_brief(research, updated)
        turn.response = "I’ve updated your requirements and checked your saved results against them."
    else:
        research.pending_brief = None
        research.budget_clarification = False
        research.needs_field = "revision"
        research.follow_up = "What would you like to change? For example, “up to 35,000 TL” or “black instead of white”."
