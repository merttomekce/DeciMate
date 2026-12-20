import re

from .budget_intent import BudgetIntent, normalized, read_budget
from .currency import ConversionUnavailable, convert_budget
from .decisions import confirm_brief
from .product_needs import distinct_uses, omitted_requirements, parse_optional_needs, requirement_map
from .research_models import Brief, NeedsAnswer, NeedsField, NeedsReading, NeedsTurn, Research

_ANY_SCREEN = re.compile(r"\b(?:any screen size|any size|no minimum screen size|ekran boyutu önemli değil|boyut fark etmez|her boyut)\b")
_NO_MIN_PRICE = re.compile(r"\b(?:no minimum price|no price floor|alt fiyat sınırı yok|minimum fiyat şartı yok)\b")
_REPLACE_USE = re.compile(r"\b(?:instead|now for|yerine|artık|kullanım amacım)\b")
_FX_RETRY = "I couldn't convert that amount. Please retry with the currency or give the equivalent in TL."
_BUDGET_HINT = "Include the currency (TL, USD, EUR or GBP), or choose No maximum."
_CHANGE_REQUEST = re.compile(r"\b(?:fikrimi de[gğ]i[sş]tirdim|de[gğ]i[sş]iklik yapmak istiyorum|changed my mind|change my (?:needs|requirements))\b")
_ADVICE_REQUEST = re.compile(
    r"\b(?:which\b[^.!?]{0,50}\b(?:best|better|should i|recommend)|"
    r"what\b[^.!?]{0,40}\b(?:recommend|suggest)|any (?:suggestions|recommendations)|"
    r"hangisi\b|ne önerirsin|önerin var mı|hangisini\s+(?:alayım|önerirsin|seçmeliyim))\b"
)


def asks_for_advice(message: str) -> bool:
    return bool(_ADVICE_REQUEST.search(normalized(message)))


def next_question(research: Research) -> tuple[NeedsField | None, str | None]:
    brief = research.brief
    turkish = re.search(r"[çğıöşü]|\b(?:istiyorum|ariyorum|telefon|televizyon|ikinci el|bakalim)\b",
                        normalized(research.request))
    answers = {turn.field: turn for turn in research.needs_turns}
    budget_turn = answers.get("budget")
    budget_intent = read_budget(budget_turn.answer or "", reply=True) if budget_turn else read_budget(research.request)
    has_budget_guidance = (
        budget_intent.no_maximum or bool(budget_turn and budget_turn.answer is None)
        or (brief.min_budget_try is None and (budget_intent.target is not None
            or any(p.startswith("Prefer a price around ") for p in brief.preferences)))
    )
    if brief.category == "other":
        if turkish:
            return "category", "Hangi ürünü arıyorsun? Örneğin telefon, laptop veya kulaklık."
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
            if turkish:
                return "budget", "Üst sınırını para birimiyle yazabilir misin? Sınırın yoksa “fark etmez” yazabilirsin."
            return "budget", "What upper price should I use? " + _BUDGET_HINT
        if turkish:
            return "budget", "En fazla ne kadar harcamak istersin? TL, USD, EUR veya GBP yazabilirsin. Sınır yoksa “fark etmez” de yeterli."
        return "budget", "What is the most you want to spend? " + _BUDGET_HINT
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


def initialize_needs(research: Research) -> None:
    extracted = research.brief
    try:
        converted, research.budget_conversion = convert_budget(research.request)
        intent = read_budget(converted)
    except ConversionUnavailable:
        intent = BudgetIntent(ambiguous=True)
        converted = None
    research.brief = budget_reading(_optional_reading(extracted, research.request), intent)
    floor, ceiling = research.brief.min_budget_try, research.brief.budget_try
    research.budget_clarification = intent.ambiguous or (floor is not None and ceiling is not None and ceiling < floor)
    if research.budget_clarification:
        research.brief = research.brief.model_copy(update={"budget_try": None})
    research.needs_field, research.follow_up = next_question(research)
    if converted is None and research.needs_field == "budget":
        research.follow_up = _FX_RETRY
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


_CHANGE_CATEGORY = re.compile(r"\b(?:instead|actually|switch to|change to|vazgeçtim|yerine|artık)\b")


def _merge(original: Brief, extracted: Brief, intent: BudgetIntent, message: str, *, clear_ceiling: bool, field: NeedsField | None = None) -> Brief:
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
    keep_existing_category = (
        original.category != "other"
        and field != "category"
        and not _CHANGE_CATEGORY.search(normalized(message))
    )
    next_category = original.category if keep_existing_category else (
        additions.category if additions.category != "other" else original.category
    )
    return Brief(
        category=next_category,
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
) -> None:
    question = research.follow_up
    message = payload.answer or ""
    try:
        converted, note = convert_budget(message)
    except ConversionUnavailable:
        research.needs_turns.append(NeedsTurn(field=field, question=question, answer=message))
        research.needs_field, research.follow_up = "budget", _FX_RETRY
        return
    intent = read_budget(converted, reply=field == "budget")
    original = research.pending_brief or research.brief
    updated = _merge(original, extracted, intent, message, clear_ceiling=payload.answer is None and field == "budget", field=field)
    conflict = _price_conflict(updated, intent)
    turn = NeedsTurn(field=field, question=question, answer=payload.answer)
    if field == "budget" and (intent.no_maximum or payload.answer is None):
        turn.response = "Üst fiyat sınırı koymadan devam ediyorum." if re.search(
            r"[çğıöşü]|fark etmez|bilmiyorum", normalized(message)
        ) else "I’ll continue without a price cap."
    research.needs_turns.append(turn)
    if research.confirmed:
        _apply_revision(research, updated, conflict, turn)
        if note and not conflict and research.brief == updated:
            research.budget_conversion = note
        _record_reading(research, extracted)
        return
    if field == "budget" or conflict or intent.no_maximum or intent.ceiling is not None:
        research.budget_clarification = conflict
    if research.budget_clarification:
        updated = updated.model_copy(update={"budget_try": None})
    if updated != research.brief:
        research.brief_version += 1
    if note or intent.ceiling or intent.floor or intent.no_maximum or payload.answer is None:
        research.budget_conversion = note if not conflict else None
    research.brief = updated
    research.needs_field, research.follow_up = next_question(research)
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
        if _CHANGE_REQUEST.search(normalized(turn.answer or "")) and not turn.question:
            research.needs_field = "revision"
            research.follow_up = "Which detail should I update? You can also keep your current requirements."
        else:
            research.needs_field = None
            research.follow_up = None
            turn.response = "I couldn’t identify a new requirement, so I kept your current search."
