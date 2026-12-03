import re
from datetime import timedelta
from decimal import Decimal
from typing import NamedTuple, Protocol

from .needs_analysis import next_question
from .research_models import Brief, Candidate, Category, Evidence, EvidenceField, now


class BriefInterpreter(Protocol):
    def draft(self, request: str) -> tuple[Brief, str | None]: ...


class ResearchCatalog(Protocol):
    def discover(self, brief: Brief) -> list[Candidate]: ...


_CATEGORY: dict[Category, str] = {
    "television": r"\b(?:tvs?|televisions?|televizyon)\b",
    "laptop": r"\b(?:laptops?|notebooks?|dizüstü)\b",
    "monitor": r"\b(?:monitors?|monitör)\b",
    "headphones": r"\b(?:headphones?|earbuds?|kulaklık)\b",
    "smartphone": r"\b(?:smartphones?|phones?|telefon)\b",
}
_PREFERENCES = {
    "Movies": ("movies", "film"),
    "Gaming": ("gaming", "oyun", "ps5"),
    "Picture quality": ("picture quality", "görüntü kalitesi"),
    "Portability": ("portability", "portable", "taşınabilir", "hafif"),
    "Battery life": ("battery life", "pil ömrü"),
}
_NUMBER = r"\d+(?:[.,\s]\d{3})*(?:[.,]\d{1,2})?"
_THOUSANDS = r"\s*(?:k|bin)\b"
_AMOUNT = rf"{_NUMBER}(?:{_THOUSANDS})?"
_CURRENCY = r"(?:₺|\b(?:tl|try|lira)\b)"
_BUDGET = re.compile(rf"(?P<before>{_AMOUNT})\s*{_CURRENCY}|{_CURRENCY}\s*(?P<after>{_AMOUNT})")
_BUDGET_REPLY = re.compile(rf"(?<![\w.,]){_NUMBER}{_THOUSANDS}")
_SCREEN = re.compile(r'(?<![\d.,])(\d{1,3}(?:[.,]\d+)?)\s*(?:inches\b|inch\b|inç\b|["″])')


def _parse_budget(text: str) -> int | None:
    match = _BUDGET.search(text)
    if match is None:
        return None
    amount = re.sub(r"\s", "", match["before"] or match["after"])
    multiplier = 1
    for suffix in ("bin", "k"):
        if amount.endswith(suffix):
            amount = amount.removesuffix(suffix)
            multiplier = 1_000
            break
    pieces = re.split(r"[.,]", amount)
    if len(pieces) > 1 and len(pieces[-1]) <= 2:
        amount = "".join(pieces[:-1]) + "." + pieces[-1]
    else:
        amount = "".join(pieces)
    value = int(Decimal(amount) * multiplier)
    return value if 0 < value <= 100_000_000 else None


def extract_demo_brief(request: str, *, budget_reply: bool = False, screen_reply: bool = False) -> Brief:
    text = request.casefold().replace("i̇", "i")
    standalone = text.strip().rstrip(".!?")
    category = next((name for name, pattern in _CATEGORY.items() if re.search(pattern, text)), "other")
    screen = _SCREEN.search(text)
    if not screen and screen_reply:
        screen = re.fullmatch(r"(\d{1,3}(?:[.,]\d+)?)", standalone)
    size = float(screen[1].replace(",", ".")) if screen else None
    budget = _parse_budget(text)
    if budget is None and budget_reply:
        amount = re.fullmatch(_AMOUNT, standalone) or _BUDGET_REPLY.search(text)
        if amount:
            budget = _parse_budget(f"{amount[0]} tl")
    preferences = [label for label, phrases in _PREFERENCES.items() if any(phrase in text for phrase in phrases)]
    approximate = re.search(r"\b(?:around|about|approximately|civarı|yaklaşık|tercihen|preferably)\b", text)
    hard_limit = re.search(r"\b(?:maximum|max|at most|up to|no more than|en fazla|en çok|üst sınır|aşmasın|geçmesin)\b", text)
    if budget and approximate and not hard_limit:
        preferences.append(f"Prefer a price around {budget:,} TL")
        budget = None
    return Brief(
        category=category,
        budget_try=budget,
        min_screen_inches=size if size is not None and 0 < size <= 200 else None,
        preferences=preferences,
    )


class DemoBriefInterpreter:
    def draft(self, request: str) -> tuple[Brief, str | None]:
        brief = extract_demo_brief(request)
        _, question = next_question(brief, [])
        return brief, question


class Item(NamedTuple):
    id: str
    name: str
    price: int | None
    screen: float | None
    note: str
    old_price: bool = False


_TELEVISIONS = (
    Item("vista-55", "Vista 55", 32_000, 55, "Larger screen and higher sample cost."),
    Item("compact-43", "Compact 43", 24_000, 43, "Lower sample cost in a smaller size."),
    Item("frame-55", "Frame 55", 29_900, 55, "Larger screen within the sample budget."),
    Item("unclear-50", "Unclear 50", 27_500, None, "Screen size needs verification."),
    Item("balanced-50", "Balanced 50", 28_500, 50, "Mid-range sample cost."),
    Item("archive-55", "Archive 55", 25_000, 55, "Only a historical sample price.", True),
)
_LAPTOPS = (
    Item("travel-14", "Travel 14", 31_000, 14, "Compact sample option."),
    Item("work-16", "Work 16", 39_000, 16, "Larger screen and higher sample cost."),
    Item("basic-15", "Basic 15", 27_000, 15.6, "Lower sample cost."),
    Item("studio-16", "Studio 16", 46_000, 16, "Higher sample cost and larger screen."),
    Item("unclear-14", "Unclear 14", None, 14, "Price needs verification."),
    Item("flex-13", "Flex 13", 34_500, 13.3, "Smallest screen in the sample."),
)


class FixtureCatalog:
    def discover(self, brief: Brief) -> list[Candidate]:
        entries = {"television": _TELEVISIONS, "laptop": _LAPTOPS}.get(brief.category, ())
        checked_at = now()
        candidates = []
        for item in entries:
            evidence = []
            observations: tuple[tuple[EvidenceField, int | float | None], ...] = (
                ("price_try", item.price), ("screen_inches", item.screen)
            )
            for field, value in observations:
                evidence.append(Evidence(
                    id=f"{item.id}-{field}",
                    field=field,
                    value=value,
                    verification="verified" if value is not None else "unknown",
                    source_label=f"Synthetic {brief.category} demo catalog",
                    checked_at=checked_at - timedelta(days=2)
                    if field == "price_try" and item.old_price else checked_at,
                    mode="fixture",
                ))
            candidates.append(Candidate(id=item.id, name=item.name, note=item.note, evidence=evidence))
        return candidates
