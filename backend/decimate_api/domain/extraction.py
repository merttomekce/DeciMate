"""Deterministic, rule-based requirement extraction from natural language.

This is the always-available baseline of the Needs Analysis Agent. When an LLM is connected
it is used first; this extractor is the fallback and the unit-testable reference
behaviour. Supports English and common Turkish phrasing.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from .categories import detect_category
from .enums import Operator, RequirementKind
from .normalization import _NUM, fold, parse_number

H, P = RequirementKind.HARD, RequirementKind.PREFERENCE


class RequirementDraft(BaseModel):
    attribute: str
    label: str = ""
    kind: RequirementKind
    operator: Operator
    value: Any = None
    unit: str | None = None
    rationale: str = ""
    source: str = "extracted"  # extracted | inferred | llm | user
    quote: str | None = None  # the user words this came from


class Extraction(BaseModel):
    category: str | None = None
    usage: list[str] = Field(default_factory=list)
    requirements: list[RequirementDraft] = Field(default_factory=list)
    no_preference_slots: list[str] = Field(default_factory=list)


_SOFT = re.compile(r"\b(prefer\w*|would like|ideally|nice to have|bonus|if possible|tercihen|olsa iyi|olursa iyi|istersem|around|about|approx\w*|roughly|yaklasik|civari)\b")
_HARD = re.compile(r"\b(must|need\w*|require\w*|have to|has to|at least|minimum|min|at most|maximum|max|no more than|mandatory|essential|zorunlu|sart|gerekli|gerekiyor|en az|en fazla|mutlaka|cannot exceed|not exceed|under|below|within|up to|maksimum|maks|altinda)\b")
_MIN_W = re.compile(r"(at least|minimum|\bmin\b|bigger than|larger than|\bover\b|\babove\b|en az|or (?:bigger|larger|more)|and (?:up|above|over)|\+|ve uzeri)")
_MAX_W = re.compile(r"(at most|maximum|\bmax\b|no more than|up to|under|below|smaller than|less than|lighter than|within|en fazla|altinda|maksimum|maks)")

_CURRENCY = r"(?:tl|₺|try|lira|turkish lira)"
_PRICE_A = re.compile(rf"(?P<n>{_NUM})\s*(?P<k>k\b|bin\b)?\s*{_CURRENCY}(?![a-z])", re.I)
_PRICE_B = re.compile(rf"(?:₺|try)\s*(?P<n>{_NUM})\s*(?P<k>k\b|bin\b)?", re.I)
_SIZE = re.compile(rf"(?P<n>{_NUM})\s*(?P<u>\"|”|″|inch(?:es)?\b|inç\b|inc\b|-inch\b|cm\b)", re.I)
_WEIGHT = re.compile(rf"(?P<n>{_NUM})\s*(?P<u>kg|kilograms?|g|grams?)\b", re.I)
_RAM = [re.compile(rf"(?P<n>{_NUM})\s*gb\s*(?:of\s*)?ram", re.I), re.compile(rf"ram\W{{0,8}}(?P<n>{_NUM})\s*gb", re.I)]
_STORAGE = re.compile(rf"(?P<n>{_NUM})\s*(?P<u>gb|tb)\s*(?:of\s*)?(?:ssd|storage|disk|hdd|nvme)", re.I)
_HZ = re.compile(r"(?P<n>\d{2,3})\s*hz", re.I)
_BATTERY = re.compile(rf"(?:battery[^.]{{0,25}}?(?P<n1>{_NUM})\s*(?:hours?|hrs?|h)\b|(?P<n2>{_NUM})\s*(?:hours?|hrs?|h)\b[^.]{{0,15}}battery)", re.I)
_WARRANTY = re.compile(r"(?P<n>\d+)\s*(?:-)?\s*(?:years?|yil)\s*warranty|warranty[^.]{0,10}?(?P<m>\d+)\s*(?:years?|yil)", re.I)
BRANDS = ("samsung lg sony philips tcl hisense vestel arcelik apple xiaomi lenovo asus hp dell acer msi huawei bose jbl sennheiser anker logitech beko dyson bosch grundig toshiba panasonic sharp nothing oneplus google oppo realme razer corsair steelseries sony").split()

_USAGE = {
    "gaming": r"\b(ps5|ps4|playstation|xbox|gaming|games?|oyun|nintendo switch|steam deck)\b",
    "movies": r"\b(movies?|films?|cinema|sinema|series|dizi)\b",
    "streaming": r"\b(netflix|youtube|streaming|disney\+?|prime video)\b",
    "sports": r"\b(sports?|football|soccer|matches|spor|mac izle)\b",
    "work": r"\b(office|work|ofis|spreadsheets?|meetings?|zoom|calls?)\b",
    "programming": r"\b(programming|coding|software development|developer|yazilim)\b",
    "video editing": r"\b(video editing|premiere|davinci|after effects|rendering)\b",
    "design": r"\b(photoshop|illustrator|figma|graphic design|3d modelling|blender)\b",
    "study": r"\b(school|university|student|study|ders|okul)\b",
    "travel": r"\b(travel|travelling|traveling|flights?|seyahat|portable)\b",
    "commuting": r"\b(commut\w+|train|bus|metro|subway|yolculuk)\b",
    "gym": r"\b(gym|workout|running|sports? activities|spor salonu)\b",
    "music": r"\b(music|muzik|audiophile)\b",
    "calls": r"\b(phone calls?|voice calls?|conference calls?)\b",
}
_CONSOLES = re.compile(r"\b(ps5|playstation 5|xbox series [xs]|xbox series)\b")
_NO_PREF = re.compile(r"\b(no preference|don'?t care|doesn'?t matter|do not care|any(?:thing)? (?:is )?(?:fine|ok)|not important|farketmez|fark etmez|onemli degil|skip|none|nothing specific)\b")


def _clauses(text: str) -> list[str]:
    parts = re.split(r"\.(?=\s|$)|[;!?\n]+|\bbut\b|\bhowever\b|\bama\b|\bfakat\b", text, flags=re.I)
    return [p.strip() for p in parts if p and p.strip()]


def _strength(clause: str, default: RequirementKind) -> RequirementKind:
    c = fold(clause)
    if _SOFT.search(c):
        return P
    if _HARD.search(c):
        return H
    return default


def _kilo(m: re.Match[str]) -> float | None:
    n = parse_number(m.group("n"))
    if n is None:
        return None
    return n * 1000 if m.groupdict().get("k") else n


def extract_usage(text: str) -> list[str]:
    t = fold(text)
    tags = [tag for tag, rx in _USAGE.items() if re.search(rx, t)]
    out = list(tags)
    for c in _CONSOLES.findall(t):
        label = "PS5" if "ps5" in c or "playstation" in c else "Xbox Series"
        if label not in out:
            out.append(label)
    return out


def usage_tags(usage: list[str]) -> set[str]:
    return {u for u in usage if u in _USAGE}


def extract_requirements(text: str, category: str | None = None) -> Extraction:
    category = category or detect_category(text)
    result = Extraction(category=category, usage=extract_usage(text))
    seen: set[tuple[str, str]] = set()

    def add(d: RequirementDraft) -> None:
        k = (d.attribute, d.operator.value)
        if k not in seen:
            seen.add(k)
            result.requirements.append(d)

    for clause in _clauses(text):
        f = fold(clause)
        # --- budget ---------------------------------------------------------
        for rx in (_PRICE_A, _PRICE_B):
            for m in rx.finditer(clause):
                amount = _kilo(m)
                if amount is None or amount <= 0:
                    continue
                if _MIN_W.search(f) and not _MAX_W.search(f) and "budget" not in f:
                    continue  # "at least 5000 TL" is not a budget cap
                add(RequirementDraft(
                    attribute="price_try", label="Price (TRY)", kind=_strength(clause, H), operator=Operator.LTE,
                    value=amount, unit="TRY", rationale="Maximum budget", quote=clause,
                ))
                break
        # --- screen size ---------------------------------------------------
        for m in _SIZE.finditer(clause):
            n = parse_number(m.group("n"))
            if n is None:
                continue
            if m.group("u").lower() == "cm":
                n = round(n / 2.54, 1)
            if not 4 <= n <= 120:
                continue
            if _MAX_W.search(f) and not _MIN_W.search(f):
                add(RequirementDraft(attribute="screen_size_in", label="Screen size (in)", kind=_strength(clause, H), operator=Operator.LTE, value=n, unit="in", rationale="Maximum screen size", quote=clause))
            elif _MIN_W.search(f):
                add(RequirementDraft(attribute="screen_size_in", label="Screen size (in)", kind=_strength(clause, H), operator=Operator.GTE, value=n, unit="in", rationale="Minimum screen size", quote=clause))
            else:
                add(RequirementDraft(attribute="screen_size_in", label="Screen size (in)", kind=P, operator=Operator.GTE, value=n, unit="in", rationale="Size mentioned without a minimum or maximum; treated as a preference until you confirm it is mandatory", quote=clause))
            break
        # --- weight --------------------------------------------------------
        m = _WEIGHT.search(clause)
        if m and (category in {"laptop", "headphones", "phone", None}) and re.search(r"weigh|light|heavy|agirlik|kg\b", f):
            n = parse_number(m.group("n"))
            if n is not None:
                unit = m.group("u").lower()
                kg = n / 1000 if unit.startswith("g") and not unit.startswith("kg") else n
                add(RequirementDraft(attribute="weight_kg", label="Weight (kg)", kind=_strength(clause, H), operator=Operator.LTE, value=round(kg, 3), unit="kg", rationale="Maximum weight", quote=clause))
        # --- memory / storage ----------------------------------------------
        for rx in _RAM:
            m = rx.search(clause)
            if m and (n := parse_number(m.group("n"))) is not None:
                add(RequirementDraft(attribute="ram_gb", label="RAM (GB)", kind=_strength(clause, P), operator=Operator.GTE, value=n, unit="GB", rationale="Minimum RAM", quote=clause))
                break
        m = _STORAGE.search(clause)
        if m and (n := parse_number(m.group("n"))) is not None:
            gb = n * 1000 if m.group("u").lower() == "tb" else n
            add(RequirementDraft(attribute="storage_gb", label="Storage (GB)", kind=_strength(clause, P), operator=Operator.GTE, value=gb, unit="GB", rationale="Minimum storage", quote=clause))
        # --- features ------------------------------------------------------
        m = _HZ.search(clause)
        if m:
            add(RequirementDraft(attribute="refresh_rate_hz", label="Refresh rate (Hz)", kind=_strength(clause, P), operator=Operator.GTE, value=float(m.group("n")), unit="Hz", rationale="Minimum refresh rate", quote=clause))
        if re.search(r"hdmi\s*2\.1", f):
            add(RequirementDraft(attribute="hdmi_2_1", label="HDMI 2.1", kind=_strength(clause, P), operator=Operator.IS_TRUE, value=True, rationale="HDMI 2.1 requested", quote=clause))
        for name, rx in (("OLED", r"\boled\b"), ("QLED", r"\bqled\b"), ("Mini LED", r"\bmini[- ]?led\b")):
            if re.search(rx, f) and not re.search(rf"(no|not|avoid|without)\s+{name.lower()}", f):
                add(RequirementDraft(attribute="panel_type", label="Panel type", kind=_strength(clause, P), operator=Operator.INCLUDES, value=name, rationale=f"{name} panel requested", quote=clause))
                break
        if re.search(r"dolby vision", f):
            add(RequirementDraft(attribute="dolby_vision", label="Dolby Vision", kind=_strength(clause, P), operator=Operator.IS_TRUE, value=True, rationale="Dolby Vision requested", quote=clause))
        if re.search(r"noise[- ]?cancel|\banc\b|gurultu engelle", f):
            add(RequirementDraft(attribute="noise_cancelling", label="Noise cancelling", kind=_strength(clause, P), operator=Operator.IS_TRUE, value=True, rationale="Noise cancelling requested", quote=clause))
        if re.search(r"\bwireless\b|\bbluetooth\b|kablosuz", f) and not re.search(r"\bwired\b|kablolu", f):
            add(RequirementDraft(attribute="wireless", label="Wireless", kind=_strength(clause, P), operator=Operator.IS_TRUE, value=True, rationale="Wireless connection requested", quote=clause))
        if re.search(r"dedicated (?:gpu|graphics)|discrete (?:gpu|graphics)|harici ekran karti", f):
            add(RequirementDraft(attribute="gpu_dedicated", label="Dedicated GPU", kind=_strength(clause, P), operator=Operator.IS_TRUE, value=True, rationale="Dedicated GPU requested", quote=clause))
        m = _BATTERY.search(clause)
        if m and (n := parse_number(m.group("n1") or m.group("n2"))) is not None:
            add(RequirementDraft(attribute="battery_hours", label="Battery life (h)", kind=_strength(clause, P), operator=Operator.GTE, value=n, unit="h", rationale="Minimum battery life", quote=clause))
        m = _WARRANTY.search(clause)
        if m:
            years = m.group("n") or m.group("m")
            add(RequirementDraft(attribute="warranty_months", label="Warranty (months)", kind=_strength(clause, P), operator=Operator.GTE, value=float(years) * 12, unit="months", rationale="Minimum warranty", quote=clause))
        if re.search(r"installments?|taksit", f):
            add(RequirementDraft(attribute="installment_available", label="Installments available", kind=P, operator=Operator.IS_TRUE, value=True, rationale="Installment payment requested", quote=clause))
        brands = [b for b in dict.fromkeys(BRANDS) if re.search(rf"\b{b}\b", f)]
        if brands:
            avoid = re.search(r"\b(avoid|no|not|except|without|hate|dislike)\b", f)
            if avoid:
                add(RequirementDraft(attribute="brand", label="Brand", kind=P, operator=Operator.NEQ, value=brands[0].title(), rationale="Brand to avoid", quote=clause))
            else:
                add(RequirementDraft(attribute="brand", label="Brand", kind=P, operator=Operator.ONE_OF, value=[b.title() for b in brands], rationale="Preferred brand", quote=clause))

    # --- inference from usage (always a preference, always labelled as inferred) -----
    if category in (None, "tv") and _CONSOLES.search(fold(text)):
        add(RequirementDraft(
            attribute="hdmi_2_1", label="HDMI 2.1", kind=P, operator=Operator.IS_TRUE, value=True, source="inferred",
            rationale="Inferred from console gaming: PS5 and Xbox Series support 4K/120 Hz over HDMI 2.1. Confirm whether you need it.", quote=None,
        ))
    return result


# --------------------------------------------------------------------------- slot answers


def is_no_preference(text: str) -> bool:
    return bool(_NO_PREF.search(fold(text)))


def extract_for_slot(slot_key: str, text: str, category: str | None) -> list[RequirementDraft]:
    """Interpret a short answer to a specific question, e.g. '55' for the screen-size question."""
    t = text.strip()
    if re.fullmatch(rf"\s*{_NUM}\s*(?:k|bin)?\s*(?:{_CURRENCY})?\s*", t, re.I):
        n = parse_number(t)
        if n is None:
            return []
        if re.search(r"(k|bin)\s*(?:" + _CURRENCY + r")?\s*$", t, re.I):
            n *= 1000
        if slot_key == "budget":
            return [RequirementDraft(attribute="price_try", label="Price (TRY)", kind=H, operator=Operator.LTE, value=n, unit="TRY", rationale="Maximum budget", quote=t)]
        if slot_key in {"min_screen_size", "screen"}:
            return [RequirementDraft(attribute="screen_size_in", label="Screen size (in)", kind=H if slot_key == "min_screen_size" else P, operator=Operator.GTE, value=n, unit="in", rationale="Minimum screen size", quote=t)]
        if slot_key == "battery":
            return [RequirementDraft(attribute="battery_hours", label="Battery life (h)", kind=P, operator=Operator.GTE, value=n, unit="h", rationale="Minimum battery life", quote=t)]
        if slot_key == "storage":
            return [RequirementDraft(attribute="storage_gb", label="Storage (GB)", kind=P, operator=Operator.GTE, value=n, unit="GB", rationale="Minimum storage", quote=t)]
    if slot_key == "gaming":
        f = fold(t)
        if re.search(r"\b(yes|120|hdmi|evet|4k)\b", f) and not re.search(r"\b(no|60 hz fine)\b", f):
            return [RequirementDraft(attribute="hdmi_2_1", label="HDMI 2.1", kind=P, operator=Operator.IS_TRUE, value=True, rationale="Wants 4K/120 Hz gaming", quote=t)]
    if slot_key == "connection":
        f = fold(t)
        if re.search(r"wireless|bluetooth|kablosuz", f):
            return [RequirementDraft(attribute="wireless", label="Wireless", kind=H if re.search(r"must|need|only", f) else P, operator=Operator.IS_TRUE, value=True, rationale="Wireless requested", quote=t)]
    return []
