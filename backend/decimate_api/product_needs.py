import re
from decimal import Decimal

from .budget_intent import normalized
from .research_models import Brief, Requirement

_NAMES = {
    "color": ("colour", "renk", "rengi"),
    "width": ("genişlik", "genişliği", "genislik", "en", "wide"),
    "height": ("yükseklik", "yüksekliği", "yukseklik", "boy", "tall"),
    "depth": ("derinlik", "derinliği", "deep"),
    "weight": ("ağırlık", "ağırlığı", "agirlik"),
    "ram": ("bellek", "memory"),
    "storage": ("depolama", "ssd"),
    "material": ("malzeme", "materyal"),
    "refresh rate": ("yenileme hızı", "yenileme hizi"),
    "panel technology": ("panel", "panel type", "display type", "display technology", "panel tipi", "ekran teknolojisi"),
    "connectivity": ("connection", "connection type", "bağlantı", "bağlantı tipi", "baglanti", "baglanti tipi", "interface"),
    "switch type": ("switch", "switches", "anahtar", "switch tipi"),
    "hot-swappable": ("hot swappable", "hotswap"),
    "connector": ("usb-c", "usb port"),
    "noise cancellation": ("anc", "active noise cancellation", "gürültü engelleme", "gurultu engelleme"),
    "use": ("use case", "usage", "kullanım", "kullanım amacı"),
}
_NAME_LOOKUP = {alias: name for name, aliases in _NAMES.items() for alias in (name, *aliases)}
_COLORS = {
    "black": "siyah", "white": "beyaz", "gray": "gri", "grey": "gri", "silver": "gümüş",
    "blue": "mavi", "green": "yeşil", "red": "kırmızı", "pink": "pembe", "beige": "bej", "purple": "mor",
    "brown": "kahverengi", "yellow": "sarı",
}
_COLOR_LOOKUP = {**{value: value for value in _COLORS.values()}, **_COLORS}
_COLOR = re.compile(r"\b(?:" + "|".join(_COLOR_LOOKUP) + r")\b")
_PANEL = re.compile(r"\b(?:qd[- ]oled|woled|oled|qled)\b")
_USE_CASES = {
    "Movies": r"\b(?:films?|movies?|sinema)\b",
    "Gaming": r"\b(?:gaming|games?|oyun\w*|ps5|xbox)\b",
    "Work": r"\b(?:work|office|ofis|iş için|is icin|uzaktan çalışma)\b",
    "University": r"\b(?:university|school|study|üniversite\w*|okul\w*|ders\w*)\b",
    "Programming": r"\b(?:coding|programming|yazılım\w*|kodlama\w*)\b",
    "Design": r"\b(?:design|tasarım\w*|photo editing|photoshop)\b",
    "Video editing": r"\b(?:video editing|video düzenleme|video montaj\w*|kurgu)\b",
    "Travel": r"\b(?:travel|commut\w*|seyahat\w*|yolculuk\w*)\b",
    "Exercise": r"\b(?:workout\w*|fitness|spor\w*|egzersiz\w*|koşu\w*)\b",
    "Calls": r"\b(?:calls|meetings|toplantı\w*|görüntülü görüşme)\b",
    "Music": r"\b(?:music|müzik\w*)\b",
    "Everyday use": r"\b(?:everyday use|daily use|günlük kullanım\w*|internette gezinme)\b",
}
_QUANTITY_TEXT = r"\d+(?:[.,]\d+)?\s*(?:inches|inch|inç|cm|mm|m|kg|g|tb|gb|mb|hz|saat|hours?|mah)\b"
_QUANTITY = re.compile(r"^(\d+(?:[.,]\d+)?)\s*([\w]*)$")
_UNITS = {
    "mm": ("cm", Decimal("0.1")), "cm": ("cm", Decimal(1)), "m": ("cm", Decimal(100)),
    "inches": ("cm", Decimal("2.54")), "inch": ("cm", Decimal("2.54")), "inç": ("cm", Decimal("2.54")),
    "g": ("kg", Decimal("0.001")), "kg": ("kg", Decimal(1)),
    "mb": ("gb", Decimal("0.001")), "gb": ("gb", Decimal(1)), "tb": ("gb", Decimal(1000)),
    "hz": ("hz", Decimal(1)), "mah": ("mah", Decimal(1)),
    "hour": ("h", Decimal(1)), "hours": ("h", Decimal(1)), "saat": ("h", Decimal(1)),
}
_LABELS = sorted(
    (re.escape(label) for label, field in _NAME_LOOKUP.items() if field in (
        "width", "height", "depth", "weight", "ram", "storage", "refresh rate",
    )), key=len, reverse=True,
)
_DIMENSION = re.compile(
    rf"\b(?P<before>{'|'.join(_LABELS)})\b\s*(?:en fazla|en az|at most|at least|up to|max(?:imum)?|min(?:imum)?|[=:])?\s*"
    rf"(?P<value>{_QUANTITY_TEXT})|(?P<other_value>{_QUANTITY_TEXT})\s+(?P<after>{'|'.join(_LABELS)})\b",
)
_PAIR = re.compile(r"(?:^|[,;\n])\s*(?P<name>[^:;,\n]{2,44}):\s*(?P<value>[^;,\n]{1,90})")
_REQUIRED = re.compile(r"\b(?:must|required|only|mutlaka|şart|zorunlu|olmalı|olmasın|sığmalı|sığsın)\b")
_PREFERRED = re.compile(r"\b(?:prefer\w*|ideally|nice to have|tercihen|olsa iyi|şart değil|zorunlu değil|optional)\b")
_MAXIMUM = re.compile(r"\b(?:at most|no wider than|up to|max(?:imum)?|maksimum|en fazla|geçmesin|aşmasın|sığmalı|sığsın)\b")
_MINIMUM = re.compile(r"\b(?:at least|min(?:imum)?|en az)\b")
_BUDGET_UNIT = re.compile(r"\b(?:tl|lira|try)\b|₺")
_REMOVED = re.compile(r"\b(?:ignore|remove|no longer care about|doesn.t matter|kaldır|önemli değil|fark etmez|istemiyorum)\b")

_CONNECTIVITY_RULES: tuple[tuple[str, str], ...] = (
    (r"\b(?:wireless|kablosuz)\b", "Wireless"),
    (r"\b(?:wired|kablolu)\b", "Wired"),
    (r"\bbluetooth\b", "Bluetooth"),
    (r"\b(?:2\.4\s*ghz|dongle)\b", "2.4 GHz"),
)
_SWITCH_PATTERN = re.compile(
    r"\b(?:(red|blue|brown|black|silver|silent|linear|tactile|clicky|kırmızı|mavi|kahverengi)\s+switches?|switches?\s*[:=]?\s*(red|blue|brown|silent|linear|tactile|clicky))\b",
)
_HOTSWAP_PATTERN = re.compile(r"\b(?:hot[- ]?swappable|hotswap|hot swap)\b")
_ANC_PATTERN = re.compile(r"\b(?:anc|active noise cancell\w*|noise cancell\w*|gürültü engelle\w*|gurultu engelle\w*)\b")
_USBC_PATTERN = re.compile(r"\b(?:usb[- ]?c|type[- ]?c)\b")
_NEGATED_BEFORE = re.compile(r"\b(?:no|not|without|instead of|hariç|istemiyorum|olmasın)\s*$")
_NEGATED_AFTER = re.compile(r"^\s*(?:olmasın|olmasin|değil|degil|istemiyorum|yerine)\b")


def attribute_key(name: str) -> str:
    text = " ".join(normalized(name).strip().split())
    return _NAME_LOOKUP.get(text, text)


def attribute_label(name: str) -> str:
    return name.upper() if name in ("ram", "ssd", "usb", "hdr", "hdmi") else name[:1].upper() + name[1:]


def requirement_map(items: list[Requirement]) -> dict[str, Requirement]:
    return {attribute_key(item.name): item for item in items}


def distinct_uses(uses: list[str]) -> list[str]:
    unique: dict[str, str] = {}
    for use in uses:
        unique.setdefault(normalized(use), use)
    return list(unique.values())[:12]


def color_value(value: str) -> str:
    return _COLOR_LOOKUP.get(normalized(value), normalized(value))


def quantity(value: str) -> tuple[Decimal, str] | None:
    match = _QUANTITY.fullmatch(normalized(value).strip())
    if not match:
        return None
    unit, factor = _UNITS.get(match[2], (match[2], Decimal(1)))
    return Decimal(match[1].replace(",", ".")) * factor, unit


def attribute_match(need: Requirement, value: str) -> bool | None:
    key = attribute_key(need.name)
    expected, observed = quantity(need.value), quantity(value)
    if expected and observed:
        if expected[1] != observed[1]:
            return None
        if need.comparison == "at_most":
            return observed[0] <= expected[0]
        if need.comparison == "at_least":
            return observed[0] >= expected[0]
        return observed[0] == expected[0]
    if need.comparison != "match" or expected or observed:
        return None
    if key == "color":
        return color_value(need.value) == color_value(value)
    return normalized(need.value) == normalized(value)


def need_text(need: Requirement) -> str:
    operator = {"match": "", "at_most": "at most ", "at_least": "at least "}[need.comparison]
    return f"{need.name}: {operator}{need.value}"


def _near(text: str, start: int, end: int) -> str:
    before = re.split(r"[,;\n]|\s+(?:and|ve|ama|but)\s+", text[:start])[-1]
    after = re.split(r"[,;\n]|\s+(?:and|ve|ama|but)\s+", text[end:])[0]
    return before[-30:] + " " + text[start:end] + " " + after[:25]


def _requirement(name: str, value: str, context: str) -> Requirement:
    comparison = "at_most" if _MAXIMUM.search(context) else "at_least" if _MINIMUM.search(context) else "match"
    if quantity(value) is None:
        comparison = "match"
    return Requirement(
        name=attribute_label(attribute_key(name)), value=value, comparison=comparison,
        required=not _PREFERRED.search(context) and (bool(_REQUIRED.search(context)) or comparison != "match"),
    )


def parse_optional_needs(request: str) -> tuple[list[str], list[Requirement]]:
    text = normalized(request)
    uses = [
        label for label, pattern in _USE_CASES.items()
        if any(not re.match(r"\s*(?:için\s+)?(?:değil|yerine)\b", text[match.end():])
               for match in re.finditer(pattern, text))
    ]
    items: list[Requirement] = []
    color = next((
        match for match in _COLOR.finditer(text)
        if not _REMOVED.search(_near(text, match.start(), match.end()))
        and not re.match(r"\s*(?:renk\s+)?(?:değil|yerine)\b", text[match.end():])
        and not re.search(r"\b(?:not|instead of)\s*$", text[:match.start()])
    ), None)
    if color:
        items.append(_requirement("Color", color[0], _near(text, color.start(), color.end())))
    panels = {
        match[0].upper().replace(" ", "-"): match for match in _PANEL.finditer(text)
        if not re.search(r"\b(?:no|not|instead of)\s*$", text[:match.start()])
        and not re.match(r"\s*(?:değil|istemiyorum|yerine)\b", text[match.end():])
    }
    if len(panels) == 1:
        value, match = next(iter(panels.items()))
        context = _near(text, match.start(), match.end())
        items.append(Requirement(name="Panel technology", value=value, required=not _PREFERRED.search(context)))
    for match in _DIMENSION.finditer(text):
        name = match["before"] or match["after"]
        value = match["value"] or match["other_value"]
        context = _near(text, match.start(), match.end())
        items.append(_requirement(name, value, context))
    conn_vals: list[str] = []
    conn_context = ""
    for pat, label in _CONNECTIVITY_RULES:
        for match in re.finditer(pat, text):
            before = text[:match.start()]
            after = text[match.end():]
            near = _near(text, match.start(), match.end())
            if _REMOVED.search(near) or _NEGATED_BEFORE.search(before) or _NEGATED_AFTER.match(after):
                continue
            if label not in conn_vals:
                conn_vals.append(label)
                conn_context = f"{conn_context} {near}".strip()
    if conn_vals:
        items.append(_requirement("Connectivity", " / ".join(conn_vals), conn_context))
    sw_match = _SWITCH_PATTERN.search(text)
    if sw_match:
        sw_val = (sw_match.group(1) or sw_match.group(2) or "").strip().capitalize()
        if sw_val and not _NEGATED_BEFORE.search(text[:sw_match.start()]):
            items.append(_requirement("Switch type", sw_val, _near(text, sw_match.start(), sw_match.end())))
    hs_match = _HOTSWAP_PATTERN.search(text)
    if hs_match and not _NEGATED_BEFORE.search(text[:hs_match.start()]) and not _REMOVED.search(_near(text, hs_match.start(), hs_match.end())):
        items.append(_requirement("Hot-swappable", "Yes", _near(text, hs_match.start(), hs_match.end())))
    anc_match = _ANC_PATTERN.search(text)
    if anc_match and not _NEGATED_BEFORE.search(text[:anc_match.start()]) and not _REMOVED.search(_near(text, anc_match.start(), anc_match.end())):
        items.append(_requirement("Noise cancellation", "Yes", _near(text, anc_match.start(), anc_match.end())))
    usb_match = _USBC_PATTERN.search(text)
    if usb_match and not _NEGATED_BEFORE.search(text[:usb_match.start()]) and not _REMOVED.search(_near(text, usb_match.start(), usb_match.end())):
        items.append(_requirement("Connector", "USB-C", _near(text, usb_match.start(), usb_match.end())))
    for match in _PAIR.finditer(request):
        key = attribute_key(match["name"])
        value = match["value"].strip().rstrip(".!?")
        if not value or key in ("price", "budget", "fiyat", "bütçe", "screen", "ekran") or _BUDGET_UNIT.search(normalized(value)):
            continue
        if key == "use":
            uses.extend(part.strip() for part in re.split(r"[/|]", value) if part.strip())
            continue
        context = normalized(value)
        numeric = re.search(_QUANTITY_TEXT, context)
        color_match = _COLOR.search(context) if key == "color" else None
        parsed = numeric[0] if numeric else color_match[0] if color_match else value
        items.append(_requirement(key, parsed, context))
    return distinct_uses(uses), list(requirement_map(items).values())[:20]


def omitted_requirements(message: str, brief: Brief) -> set[str]:
    text = normalized(message)
    keys = set()
    for item in brief.requirements:
        key = attribute_key(item.name)
        labels = (key, *_NAMES.get(key, ()))
        match = re.search(r"\b(?:" + "|".join(re.escape(label) for label in labels) + r")\b", text)
        if match and _REMOVED.search(_near(text, match.start(), match.end())):
            keys.add(key)
    return keys


def extract_reply_features(question: str | None, answer: str) -> tuple[list[Requirement], list[str]]:
    """Capture standalone feature answers when replying to a follow-up question."""
    cleaned = " ".join(answer.strip().rstrip(".!").split())
    if not cleaned or "?" in cleaned:
        return [], []
    folded = normalized(cleaned)
    if _BUDGET_UNIT.search(folded) or re.fullmatch(r"(?:around|about|approx\w*|yaklaşık|civarında|civari|max(?:imum)?|min(?:imum)?)?\s*\d[\d.,\s]*k?", folded):
        return [], []
    q_folded = normalized(question or "")
    items: list[Requirement] = []
    prefs: list[str] = []
    if q_folded and any(tok in q_folded for tok in ("switch", "anahtar")):
        sw = re.search(r"\b(red|blue|brown|black|silver|silent|linear|tactile|clicky|kırmızı|mavi|kahverengi)\b", folded)
        if sw:
            items.append(_requirement("Switch type", sw.group(1).capitalize(), folded))
    # Preserve concise standalone preferences like "TKL", "Ergonomic", "Espresso", "IPS"
    if not items and not _REMOVED.search(folded) and 2 <= len(cleaned) <= 48 and len(cleaned.split()) <= 5:
        if folded not in _COLOR_LOOKUP and not re.search(r"\b(?:yes|no|evet|hayır|hayir|skip|geç|gec|fark etmez|anything)\b", folded):
            prefs.append(cleaned[:1].upper() + cleaned[1:])
    return items, prefs
