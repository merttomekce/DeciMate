import re
from datetime import timedelta
from typing import NamedTuple, Protocol, runtime_checkable

from .budget_intent import normalized, read_budget
from .needs_analysis import budget_reading
from .product_needs import parse_optional_needs
from .research_models import (
    AttributeEvidence, Brief, Candidate, Category, Evidence, EvidenceField, SourceDocument, normalize_category_name, now,
)


class BriefInterpreter(Protocol):
    def draft(self, request: str) -> tuple[Brief, str | None]: ...


class ResearchCatalog(Protocol):
    def discover(self, brief: Brief) -> list[Candidate]: ...


_CATEGORY: dict[Category, str] = {
    "television": r"\b(?:tvs?|televisions?|televizyon)\b",
    "laptop": r"\b(?:laptops?|notebooks?|dizüstü|dizustu|laptoplar)\b",
    "monitor": r"\b(?:monitors?|monitör)\b",
    "headphones": r"\b(?:headphones?|earbuds?|kulaklık|kulaklik|kulaklığı)\b",
    "smartphone": r"\b(?:smartphones?|phones?|telefon|iphone|cep telefonu)\b",
}
_LEADING_INTENT = re.compile(
    r"^(?:(?:hi|hello|hey|merhaba|selam)[,!.\s]+)*"
    r"(?:(?:i(?:\s+am|'m)?\s+)?(?:looking\s+for|searching\s+for|shopping\s+for|need|want(?:\s+to\s+buy)?|would\s+like)|"
    r"can\s+you\s+(?:recommend|suggest|find)(?:\s+me)?|recommend(?:\s+me)?|suggest(?:\s+me)?|find(?:\s+me)?|"
    r"show\s+me|help\s+me\s+(?:find|choose|pick))(?:\s+(?:a|an|the|some|good|best|nice|new|cheap|affordable|reliable))*\s+"
)
_TRAILING_CLAUSE = re.compile(
    r"\s*(?:[,;]|\b(?:with|without|under|below|above|over|around|about|up\s+to|at\s+most|at\s+least|"
    r"between|max(?:imum)?|min(?:imum)?|budget|price|cost|preferably|ideally|especially|that\s+has|"
    r"that\s+is|which|for|from|in\s+black|in\s+white|in\s+silver|by\s+\w+|tercihen|en\s+fazla|en\s+az|"
    r"yaklaşık|civarında|bütçe|bütçem|fiyat|altında|üstü|olmalı|olsun|özellikli|marka|olarak)\b).*$"
)
_TRAILING_TR_VERB = re.compile(
    r"\s+(?:arıyorum|ariyorum|almak\s+istiyorum|alacağım|alacagim|istiyorum|bakıyorum|bakiyorum|"
    r"lazım|lazim|gerekiyor|önerir\s+misin|onerir\s+misin|önerisi|onerisi|tavsiye(?:si)?|"
    r"araştırıyorum|arastiriyorum|seçmek\s+istiyorum|secemiyorum|için\s+öneri|bulabilir\s+misin)\b.*$"
)
_FILTER_MODIFIER_WORDS = {
    "a", "an", "the", "some", "good", "best", "nice", "new", "cheap", "affordable", "reliable",
    "quality", "bir", "iyi", "en", "güzel", "guzel", "uygun", "fiyatlı", "fiyatli", "yeni",
    "black", "white", "gray", "grey", "silver", "blue", "green", "red", "pink", "beige", "purple",
    "brown", "yellow", "gold", "siyah", "beyaz", "gri", "gümüş", "gumus", "mavi", "yeşil", "yesil",
    "kırmızı", "kirmizi", "pembe", "bej", "mor", "kahverengi", "sarı", "sari",
    "wireless", "wired", "bluetooth", "kablosuz", "kablolu", "usb", "waterproof", "vegan",
    "matte", "mat", "dewy", "satin", "saten", "radiant", "luminous", "glossy", "sheer", "natural",
    "doğal", "dogal", "parlak", "ıslak", "islak", "yarı", "yari", "full", "medium", "light",
    "hafif", "orta", "yüksek", "yuksek", "tam", "kapatıcı", "kapatici", "uzun", "kalıcı", "kalici",
    "spf", "oily", "dry", "combination", "sensitive", "yağlı", "yagli", "kuru", "karma", "hassas",
    "ciltler", "cilt", "second-hand", "second", "hand", "used", "ikinci", "el", "sıfır", "sifir",
    "ergonomic", "quiet", "silent", "sessiz", "mini", "compact", "kompakt", "portable", "taşınabilir",
    "tasinabilir", "lightweight", "heavy", "large", "small", "big", "büyük", "buyuk", "küçük", "kucuk",
    "tl", "try", "usd", "eur", "gbp", "lira", "dolar", "euro", "sterlin",
}
_NON_PRODUCT_WORDS = {
    "one", "ones", "item", "items", "product", "products", "thing", "things", "tane", "ürün", "urun",
    "would", "rather", "like", "prefer", "also", "too", "either", "only", "just", "open", "want",
    "don't", "dont", "do", "does", "didn't", "not", "never", "no", "i'd", "i'm", "we", "me", "my",
    "pre", "owned", "pre-owned", "preowned", "loved", "pre-loved", "previously", "used", "kullanılmış",
    "kullanilmis", "sıfır", "sifir", "olabilir", "olur", "bakalım", "bakalim", "göster", "goster",
    "de", "da", "ise", "var", "yok", "bazı", "bazi", "tüm", "tum", "hepsi", "ikisi",
    "satın", "almak", "istiyorum", "istemiyorum", "istemem",
}
_NON_PRODUCT_REPLIES = {
    "hi", "hello", "hey", "merhaba", "selam", "thanks", "thank you", "ok", "okay", "yes", "no",
    "evet", "hayır", "hayir", "tamam", "fark etmez", "bilmiyorum", "yok", "any", "none", "skip",
    "no maximum", "no budget", "doesn't matter", "not sure", "cheap", "expensive", "around",
}
_TR_REQUEST_FOR = re.compile(r"^(?:.*?\b(?:için|icin)\s+)?(.+?)(?:\s+(?:arıyorum|ariyorum|almak\s+istiyorum|istiyorum|bakıyorum|bakiyorum|lazım|lazim|önerisi|onerisi|tavsiyesi))$")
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


_KNOWN_QUERY_BRANDS = (
    "la roche posay", "estee lauder", "golden rose", "rival de loop", "head & shoulders", "rare beauty",
    "maybelline", "loreal", "l'oreal", "l'oréal", "logitech", "razer", "corsair", "steelseries",
    "keychron", "hyperx", "rampage", "samsung", "philips", "lenovo", "asus", "msi", "dell", "acer",
    "sony", "apple", "flormar", "pastel", "beaulis", "essence", "catrice", "isana", "garnier",
    "nivea", "cerave", "vichy", "bioderma", "the ordinary", "neutrogena", "pantene", "elseve",
    "gliss", "elidor", "technic", "revolution", "sephora", "fenty", "dior", "chanel", "clinique",
    "nyx", "mac", "note", "edding",
)
_KNOWN_BRAND_RE = re.compile(
    r"^(?P<brand>" + "|".join(re.escape(b) for b in _KNOWN_QUERY_BRANDS) + r")\s+(?P<rest>.+)$",
    re.I,
)


def _strip_filter_modifiers(phrase: str) -> str:
    cleaned = re.sub(r"\b\d+(?:[.,]\d+)?\s*(?:tl|try|usd|eur|gbp|lira|inç|inch|inches|cm|mm|kg|g|gr|ml|gb|tb|hz|spf|₺)\b", " ", phrase)
    cleaned = re.sub(r"[^\w\sçğıöşüÇĞİÖŞÜ'-]", " ", cleaned)
    tokens = [tok.strip("'-") for tok in cleaned.split() if tok.strip("'-")]
    # Keep product noun words; drop standalone filter adjectives/colors/connectivity/budget/control units.
    kept = [
        tok for tok in tokens
        if tok.casefold() not in _FILTER_MODIFIER_WORDS
        and tok.casefold() not in _NON_PRODUCT_WORDS
        and len(tok) >= 2
    ]
    if not kept:
        return "other"
    joined = " ".join(kept)
    bm = _KNOWN_BRAND_RE.match(joined)
    if bm and bm.group("rest").strip():
        joined = bm.group("rest").strip()
    # Keep at most the trailing 3 noun tokens so verbose sentences stay clean search queries.
    candidate = " ".join(joined.split()[-3:])
    return normalize_category_name(candidate)


def detect_product_category(request: str, *, category_reply: bool = False) -> Category:
    text = normalized(request).strip()
    if not text:
        return "other"
    standalone = text.strip().rstrip(".!?")
    if standalone in _NON_PRODUCT_REPLIES:
        return "other"
    # Reject pure price/number/unit replies so follow-up turns never overwrite category.
    if re.fullmatch(r"(?:around|about|under|below|max|min|up to|at most|at least|yaklaşık|en fazla|en az)?\s*\d[\d.,\s]*\s*(?:tl|try|usd|eur|gbp|lira|k|bin|inç|inch|inches|cm|mm|₺)?(?:\s+(?:civarında|altında|üstü|ve üzeri|ve altı))?", standalone):
        return "other"
    # Strip second-hand/source-control phrasing before inspecting product nouns so control turns stay category="other".
    cleaned_for_noun = re.sub(
        r"\b(?:(?:ikinci|2(?:nci)?)\s*\.?\s*el(?:den|lere|leri|e|ini|in|de|i)?|kullanılmış\w*|kullanilmis\w*|az\s+kullanılmış\w*|"
        r"second[\s-]*hand|pre[\s-]*(?:owned|loved)|previously\s+owned|bakalım|bakalim)\b",
        " ",
        standalone,
    )
    cleaned_for_noun = " ".join(cleaned_for_noun.split())
    if not cleaned_for_noun:
        return "other"
    if not category_reply and all(
        tok.casefold() in _FILTER_MODIFIER_WORDS or tok.casefold() in _NON_PRODUCT_WORDS
        for tok in re.findall(r"[\wçğıöşüÇĞİÖŞÜ'-]+", cleaned_for_noun)
    ):
        return "other"
    # Check canonical tech names first (unless a compound peripheral like "gaming keyboard" or "laptop bag" appears).
    has_compound_noun = bool(re.search(r"\b(?:keyboard|klavye|mouse|fare|bag|çanta|canta|stand|dock|hub|case|kılıf|kilif|charger|şarj|sarj|cable|kablo)\b", text))
    if not has_compound_noun:
        for name, pattern in _CATEGORY.items():
            if re.search(pattern, text):
                return name
    # Try English natural-language buying phrasing ("I want a black wireless gaming keyboard with...").
    en_match = _LEADING_INTENT.match(cleaned_for_noun)
    if en_match:
        tail = cleaned_for_noun[en_match.end():]
        tail = _TRAILING_CLAUSE.sub("", tail)
        tail = _TRAILING_TR_VERB.sub("", tail)
        detected = _strip_filter_modifiers(tail)
        if detected != "other":
            return detected
    # Try Turkish buying phrasing ("yağlı ciltler için mat fondöten arıyorum").
    tr_match = _TR_REQUEST_FOR.match(cleaned_for_noun)
    if tr_match:
        core = _TRAILING_CLAUSE.sub("", tr_match[1])
        detected = _strip_filter_modifiers(core)
        if detected != "other":
            return detected
    # Explicit direct category reply or short product query (e.g., "Mechanical keyboard", "Mechanical keyboard under 3000 TL").
    core = _TRAILING_CLAUSE.sub("", cleaned_for_noun)
    core = _TRAILING_TR_VERB.sub("", core)
    if category_reply or (core.strip() and len(core.split()) <= 4):
        if not re.search(r"[:=]", core) and not re.search(r"\b(?:which|what|how|why|can|should|does|is|are|hangisi|neden|nasıl)\b", core):
            # Avoid turning pure filter/control words like "Wireless" or "Matte" into a product category.
            if not category_reply and all(
                tok.casefold() in _FILTER_MODIFIER_WORDS or tok.casefold() in _NON_PRODUCT_WORDS
                for tok in core.split()
            ):
                return "other"
            detected = _strip_filter_modifiers(core)
            if detected != "other":
                return detected
    # Fallback: infer product noun phrase only when explicit buying intent words appear.
    if not category_reply:
        core = _TRAILING_CLAUSE.sub("", cleaned_for_noun)
        core = _TRAILING_TR_VERB.sub("", core)
        if re.search(r"\b(?:looking|want|need|recommend|suggest|arıyorum|istiyorum|bakıyorum|öneri|tavsiye)\b", cleaned_for_noun):
            detected = _strip_filter_modifiers(core)
            if detected != "other":
                return detected
    return "other"


def extract_demo_brief(
    request: str, *, budget_reply: bool = False, screen_reply: bool = False, category_reply: bool = False,
) -> Brief:
    text = normalized(request)
    standalone = text.strip().rstrip(".!?")
    category = "other" if (budget_reply or screen_reply) else detect_product_category(request, category_reply=category_reply)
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
