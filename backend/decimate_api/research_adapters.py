import re
from datetime import timedelta
from typing import NamedTuple, Protocol, runtime_checkable

from .budget_intent import normalized, read_budget
from .needs_analysis import budget_reading
from .product_needs import parse_optional_needs
from .research_models import (
    AttributeEvidence,
    Brief,
    Candidate,
    Evidence,
    EvidenceField,
    SourceDocument,
    normalize_category_name,
    now,
)


class BriefInterpreter(Protocol):
    def draft(self, request: str) -> tuple[Brief, str | None]: ...


class ResearchCatalog(Protocol):
    def discover(self, brief: Brief) -> list[Candidate]: ...


_CORE_CATEGORY_PATTERNS: tuple[tuple[str, str], ...] = (
    ("television", r"\b(?:tvs?|televisions?|televizyon\w*)\b"),
    ("laptop", r"\b(?:laptops?|notebooks?|dizüstü(?:\s+bilgisayar\w*)?)\b"),
    ("monitor", r"\b(?:monitors?|monitör\w*)\b"),
    ("headphones", r"\b(?:headphones?|earbuds?|earphones?|kulaklık\w*)\b"),
    ("smartphone", r"\b(?:smartphones?|phones?|cep\s+telefon\w*|akıllı\s+telefon\w*|telefon\w*)\b"),
)
_ACCESSORY_SUFFIX = re.compile(
    r"\b(?:tv|television|televizyon|laptop|notebook|monitor|monitör|phone|telefon)\s+"
    r"(?:stands?|mounts?|arms?|bags?|backpacks?|cases?|covers?|chargers?|cables?|holsters?|"
    r"stand[ıi]?|ask[ıi]s[ıi]?|[çc]antas[ıi]?|k[ıi]l[ıi]f[ıi]?|kolu|şarj\w*|kablosu)\b"
)
_EN_BUYING = re.compile(
    r"\b(?:i'?m\s+looking\s+for|looking\s+for|searching\s+for|shopping\s+for|"
    r"i\s+(?:am\s+)?(?:want|need|would\s+like)|i'?d\s+like|want(?:ing)?|need(?:ing)?|"
    r"buy(?:ing)?|recommend(?:\s+me)?|find\s+me|show\s+me|get\s+me)\s+(?:(?:an|a|the|some|any)\s+)?([^.,;!?\n]+)"
)
_TR_BUYING = re.compile(
    r"(?:^|[.,;!?\n])\s*([^.,;!?\n]+?)\s+"
    r"(?:arıyorum|ariyorum|istiyorum|alacağım|alacagim|bakıyorum|bakiyorum|"
    r"lazım|lazim|gerekiyor|önerir\s*misin(?:iz)?|onerir\s*misin(?:iz)?|önerisi|onerisi|tavsiyesi|almak\s+istiyorum)\b"
)
_TR_USE_FOR = re.compile(r"\b(?:için|icin|bütçeyle|butceyle|bütçe\s+ile|butce\s+ile)\s+(.+)$")
_TAIL_SPLIT = re.compile(
    r"\s*(?:\b(?:for|with|under|below|above|over|around|about|at\s+most|at\s+least|max(?:imum)?|min(?:imum)?|no\s+price|"
    r"that\s+(?:is|has|can|supports?)|which\s+(?:is|has|can)|who|without|"
    r"için|icin|altı|alti|altında|altinda|üstü|ustu|üzeri|uzeri|civar[ıi]nda|civari|bütçe\w*|butce\w*|fiyat\w*)\b|[.,;!?])"
)
_BUDGET_PREFIX = re.compile(
    r"^(?:around|about|approx(?:imately)?|under|below|up\s+to|max(?:imum)?|min(?:imum)?|at\s+(?:most|least)|"
    r"\d+(?:[.,\s]\d+)*\s*(?:k|bin|tl|try|lira)?\s*(?:₺|tl|try|lira|bütçe\w*|butce\w*)?(?:\s*(?:ile|ve|civar[ıi]\w*|alt[ıi]\w*))?|"
    r"₺\s*\d+(?:[.,\s]\d+)*)\s+",
)
_COLOR_MODIFIER = re.compile(
    r"^(?:black|white|gray|grey|silver|blue|green|red|pink|beige|purple|brown|yellow|"
    r"siyah|beyaz|gri|gümüş|gumus|mavi|yeşil|yesil|kırmızı|kirmizi|pembe|bej|mor|kahverengi|sarı|sari)\s+"
)
_LEADING_FILLER = re.compile(
    r"^(?:a|an|the|bir|yeni|new|good|best|cheap|affordable|en\s+iyi|güzel|guzel|kaliteli|uygun(?:\s+fiyatlı)?)\s+"
)
_NON_PRODUCT_STANDALONES = {
    "wireless", "kablosuz", "wired", "kablolu", "bluetooth", "yes", "no", "evet", "hayır", "hayir",
    "skip", "skipped", "geç", "gec", "no maximum", "any size", "any screen size", "fikrimi değiştirdim",
    "changed my mind", "black", "white", "gray", "grey", "silver", "siyah", "beyaz", "gri", "red",
    "blue", "brown", "tkl", "hot-swappable", "hotswap", "anc", "oled", "qled", "usb-c", "gaming", "movies",
}


def _clean_product_phrase(raw: str) -> str:
    text = normalized(raw).strip().rstrip(".!?")
    text = re.sub(r"^[^a-z0-9çğıöşü]+|[^a-z0-9çğıöşü]+$", "", text)
    if not text:
        return ""
    text = _TAIL_SPLIT.split(text, maxsplit=1)[0].strip()
    for _ in range(4):
        prev = text
        text = _BUDGET_PREFIX.sub("", text).strip()
        text = _LEADING_FILLER.sub("", text).strip()
        if text == prev:
            break
    # Strip trailing standalone price/quantity fragments
    text = re.sub(r"\s+\d+(?:[.,]\d+)?\s*(?:tl|try|lira|k|bin|₺|cm|mm|inç|inch|inches|gb|tb|hz)\b.*$", "", text).strip()
    words = text.split()
    if len(words) > 1 and words[0] in ("siyah", "beyaz", "gri", "black", "white", "gray", "grey", "silver"):
        remainder = " ".join(words[1:])
        if any(re.search(pat, remainder) for _, pat in _CORE_CATEGORY_PATTERNS) or len(words) >= 2:
            # Strip leading color only if followed by a known noun or multi-word product noun
            if any(re.search(pat, remainder) for _, pat in _CORE_CATEGORY_PATTERNS):
                text = remainder
    text = " ".join(text.split())
    if not text or len(text) < 2 or "?" in raw:
        return ""
    if text in _NON_PRODUCT_STANDALONES:
        return ""
    if re.fullmatch(r"[\d.,\s]+(?:k|bin|tl|try|lira|₺)?", text):
        return ""
    if len(text.split()) > 6:
        return ""
    return normalize_category_name(text)


def detect_product_category(request: str, *, category_reply: bool = False) -> str:
    """Dynamically detect an arbitrary Turkish or English product category from a request."""
    text = normalized(request)
    if not text.strip():
        return "other"

    head_clause = re.split(r"[;\n]", text, maxsplit=1)[0]

    # 1. Explicit accessory compound (e.g., "tv stand", "laptop bag") before single-noun canonical matching
    acc = _ACCESSORY_SUFFIX.search(head_clause)
    if acc:
        cleaned = _clean_product_phrase(acc.group(0))
        if cleaned != "other":
            return cleaned

    # 2. Explicit buying phrase in English or Turkish
    for pattern in (_EN_BUYING, _TR_BUYING):
        match = pattern.search(head_clause)
        if match:
            raw_phrase = match.group(1)
            candidate = _clean_product_phrase(raw_phrase)
            if not _ACCESSORY_SUFFIX.search(normalized(raw_phrase)):
                for core, core_pat in _CORE_CATEGORY_PATTERNS:
                    if re.search(core_pat, candidate) or re.search(core_pat, normalized(raw_phrase)):
                        return core
            if candidate != "other":
                return candidate

    # 3. Canonical electronics categories mentioned anywhere in request (when not an accessory)
    for core, core_pat in _CORE_CATEGORY_PATTERNS:
        if re.search(core_pat, head_clause):
            return core

    # 4. Turkish contextual tail after 'için' / 'bütçeyle'
    tr_tail = _TR_USE_FOR.search(head_clause)
    if tr_tail:
        candidate = _clean_product_phrase(tr_tail.group(1))
        if candidate != "other":
            return candidate

    # 5. Short direct product phrases ("Mechanical keyboard", "Coffee machine", "Office chair", "Kahve makinesi")
    if category_reply or (
        len(head_clause.split()) <= 8
        and ":" not in head_clause
        and not re.search(r"\b(?:budget|bütçe|fiyat|price|raise|remove|instead|yerine|change|değiştir)\b", head_clause)
    ):
        candidate = _clean_product_phrase(head_clause)
        if candidate != "other":
            return candidate

    return "other"


_PREFERENCES = {
    "Movies": ("movies", "film"),
    "Gaming": ("gaming", "oyun", "ps5"),
    "Picture quality": ("picture quality", "görüntü kalitesi"),
    "Portability": ("portability", "portable", "taşınabilir", "hafif"),
    "Battery life": ("battery life", "pil ömrü"),
}
_SCREEN = re.compile(
    r'(?<![\d.,])(\d{1,3}(?:[.,]\d+)?)\s*(?:inches\b|inch\b|inç\b|["″])'
    r'(?!\s+(?:genişlik\w*|yükseklik\w*|derinlik\w*|wide|width|height|depth)\b)',
)
_PHYSICAL_SIZE = re.compile(r'\b(?:genişlik\w*|yükseklik\w*|derinlik\w*|width|height|depth)\s*[:=]?\s*$')


def extract_demo_brief(
    request: str,
    *,
    budget_reply: bool = False,
    screen_reply: bool = False,
    category_reply: bool = False,
) -> Brief:
    text = normalized(request)
    standalone = text.strip().rstrip(".!?")
    category = (
        "other"
        if (budget_reply or screen_reply)
        else detect_product_category(request, category_reply=category_reply)
    )
    screen = next((match for match in _SCREEN.finditer(text) if not _PHYSICAL_SIZE.search(text[:match.start()])), None)
    if not screen and screen_reply:
        screen = re.fullmatch(r"(\d{1,3}(?:[.,]\d+)?)", standalone)
    size = float(screen[1].replace(",", ".")) if screen else None
    preferences = [label for label, phrases in _PREFERENCES.items() if any(phrase in text for phrase in phrases)]
    use_cases, requirements = parse_optional_needs(request)
    brief = Brief(
        category=category,
        min_screen_inches=size if size is not None and 0 < size <= 200 else None,
        preferences=preferences,
        use_cases=use_cases,
        requirements=requirements,
    )
    return budget_reading(brief, read_budget(request, reply=budget_reply))


class DemoBriefInterpreter:
    def draft(self, request: str) -> tuple[Brief, str | None]:
        return extract_demo_brief(request), None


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

_CATALOG_ATTRIBUTES = {
    "vista-55": ("Black", "123 cm", ("Movies", "Gaming")),
    "compact-43": ("Black", "97 cm", ("Movies",)),
    "frame-55": ("White", "122 cm", ("Movies", "Gaming")),
    "unclear-50": ("Gray", None, ("Movies",)),
    "balanced-50": ("Black", "112 cm", ("Movies", "Gaming")),
    "archive-55": ("Silver", "123 cm", ("Movies",)),
    "travel-14": ("Silver", "31 cm", ("Travel", "University", "Work")),
    "work-16": ("Black", "36 cm", ("Programming", "Work")),
    "basic-15": ("Black", "36 cm", ("University", "Work")),
    "studio-16": ("Gray", "36 cm", ("Design", "Video editing", "Programming")),
    "unclear-14": ("Silver", "32 cm", ("Travel", "Work")),
    "flex-13": ("White", "30 cm", ("University", "Travel")),
}


_REVIEWS = {
    "vista-55": ("VISTA-55", ("Kurulumu kolaydı.\n\nKaranlık sahnelerde ayrıntılar belirgin.", "Ayakları kolayca taktım.")),
    "balanced-50": ("VISTA-50", ("Menü geçişleri yavaş.", "Ekran küçük odama uygun.")),
}


@runtime_checkable
class DocumentCatalog(Protocol):
    def documents(self, candidates: list[Candidate]) -> list[tuple[str, SourceDocument]]: ...


class FixtureCatalog:
    def documents(self, candidates: list[Candidate]) -> list[tuple[str, SourceDocument]]:
        documents = []
        checked_at = now()
        for candidate in candidates:
            if candidate.id not in _REVIEWS:
                continue
            model_code, reviews = _REVIEWS[candidate.id]
            for index, text in enumerate(reviews, start=1):
                document = SourceDocument(
                    model_code=model_code, kind="review", mode="fixture", checked_at=checked_at,
                    source_url=f"https://example.invalid/reviews/{candidate.id}/{index}", text=text,
                )
                documents.append((candidate.id, document))
        return documents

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
            color, width, uses = _CATALOG_ATTRIBUTES[item.id]
            specs = [("Color", color), ("Width", width), *(("Use", value) for value in uses)]
            attributes = [
                AttributeEvidence(
                    id=f"{item.id}-attribute-{index}", name=name, value=value,
                    verification="verified", source_label="Synthetic demo catalog",
                )
                for index, (name, value) in enumerate(specs) if value is not None
            ]
            review_set = _REVIEWS.get(item.id)
            candidates.append(Candidate(
                id=item.id, name=item.name, note=item.note, evidence=evidence, attributes=attributes,
                model_code=review_set[0] if review_set else None,
            ))
        return candidates
