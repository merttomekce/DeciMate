"""Specification normalization.

Turns free-form labels and values ("Ekran Boyutu", "139 cm (55\")", "29.999,00 TL",
"Yes") into canonical attribute keys and typed values. Nothing is guessed: a value
that cannot be parsed returns ``None`` instead of a made-up number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_TR = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g", "ü": "u", "Ü": "u", "ö": "o", "Ö": "o", "ç": "c", "Ç": "c"})


def fold(text: str) -> str:
    """Lowercase, strip Turkish diacritics and punctuation."""
    text = text.translate(_TR).lower()
    return re.sub(r"[^a-z0-9.+]+", " ", text).strip()


def snake(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", fold(text)).strip("_")


# --------------------------------------------------------------------------- numbers

_NUM = r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?"
NUM_RE = re.compile(_NUM)


def parse_number(token: str) -> float | None:
    """Parse Turkish/English formatted numbers: 29.999,00 / 30,000 / 54.6 / 1,5."""
    m = NUM_RE.search(token.replace("\u00a0", " "))
    if not m:
        return None
    s = m.group(0)
    if "." in s and "," in s:
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        thou = "," if dec == "." else "."
        s = s.replace(thou, "").replace(dec, ".")
    elif "." in s or "," in s:
        sep = "." if "." in s else ","
        parts = s.split(sep)
        if len(parts) > 2 or len(parts[-1]) == 3:  # thousands grouping
            s = "".join(parts)
        else:
            s = ".".join(parts)
    try:
        return float(s)
    except ValueError:
        return None


# --------------------------------------------------------------------------- definitions


@dataclass(frozen=True)
class SpecDef:
    key: str
    label: str
    vtype: str  # number | bool | text
    unit: str | None
    aliases: tuple[str, ...]


def _d(key: str, label: str, vtype: str, unit: str | None, *aliases: str) -> SpecDef:
    return SpecDef(key, label, vtype, unit, tuple(fold(a) for a in aliases))


CANONICAL: dict[str, SpecDef] = {
    s.key: s
    for s in [
        _d("price_try", "Price (TRY)", "number", "TRY", "price", "fiyat", "satis fiyati", "price try"),
        _d("screen_size_in", "Screen size (in)", "number", "in", "screen size", "display size", "diagonal", "screen diagonal", "ekran boyutu", "ekran boyu", "ekran ebati", "ekran", "ekran boyutu inc", "display size inch"),
        _d("refresh_rate_hz", "Refresh rate (Hz)", "number", "Hz", "refresh rate", "native refresh rate", "panel refresh rate", "screen refresh frequency", "screen refresh rate", "yenileme hizi", "yenileme frekansi", "ekran yenileme hizi", "ekran yenileme frekansi", "panel yenileme hizi"),
        _d("hdmi_2_1", "HDMI 2.1", "bool", None, "hdmi 2.1", "hdmi 2.1 support", "hdmi 2.1 destegi"),
        _d("hdmi_2_1_ports", "HDMI 2.1 ports", "number", None, "hdmi 2.1 ports", "hdmi 2.1 port count", "hdmi 2.1 girisi"),
        _d("hdmi_ports", "HDMI ports", "number", None, "hdmi ports", "hdmi inputs", "hdmi girisi", "hdmi giris sayisi", "hdmi"),
        _d("panel_type", "Panel type", "text", None, "panel type", "display type", "display technology", "panel technology", "panel tipi", "ekran tipi", "panel", "goruntu teknolojisi", "ekran teknolojisi", "panel teknolojisi", "ekran paneli"),
        _d("resolution", "Resolution", "text", None, "resolution", "cozunurluk", "ekran cozunurlugu", "screen resolution"),
        _d("resolution_class", "Resolution class", "text", None, "resolution class", "cozunurluk formati", "cozunurluk sinifi"),
        _d("vrr", "VRR", "bool", None, "vrr", "variable refresh rate", "degisken yenileme hizi"),
        _d("hdr_formats", "HDR formats", "text", None, "hdr", "hdr formats", "hdr destegi", "hdr formatlari"),
        _d("release_year", "Release year", "number", None, "release year", "model year", "cikis yili", "model yili"),
        _d("dolby_vision", "Dolby Vision", "bool", None, "dolby vision"),
        _d("os", "Operating system", "text", None, "operating system", "os", "isletim sistemi"),
        _d("ram_gb", "RAM (GB)", "number", "GB", "ram", "memory", "ram capacity", "bellek", "ram kapasitesi", "sistem bellegi", "ram bellek kapasitesi", "ram bellek"),
        _d("storage_gb", "Storage (GB)", "number", "GB", "storage", "ssd", "ssd capacity", "disk capacity", "depolama", "depolama kapasitesi", "disk kapasitesi", "dahili hafiza", "dahili depolama", "internal storage", "ssd kapasitesi"),
        _d("cpu", "Processor", "text", None, "cpu", "processor", "islemci", "islemci tipi", "islemci modeli", "islemci ailesi", "chipset", "yonga seti"),
        _d("gpu", "Graphics", "text", None, "gpu", "graphics", "graphics card", "ekran karti", "ekran karti modeli", "grafik islemci", "ekran karti tipi"),
        _d("gpu_dedicated", "Dedicated GPU", "bool", None, "dedicated gpu", "discrete gpu", "dedicated graphics", "harici ekran karti"),
        _d("weight_kg", "Weight (kg)", "number", "kg", "weight", "product weight", "agirlik", "urun agirligi", "cihaz agirligi"),
        _d("battery_hours", "Battery life (h)", "number", "h", "battery life", "playtime", "pil omru", "batarya omru", "pil suresi", "sarj suresi", "kullanim suresi"),
        _d("battery_mah", "Battery capacity (mAh)", "number", "mAh", "battery capacity", "battery", "pil kapasitesi", "batarya kapasitesi", "pil gucu", "batarya"),
        _d("camera_mp", "Main camera (MP)", "number", "MP", "main camera", "rear camera", "camera", "kamera", "ana kamera", "arka kamera", "kamera cozunurlugu", "arka kamera cozunurlugu"),
        _d("wireless", "Wireless", "bool", None, "wireless", "bluetooth", "kablosuz", "kablosuz baglanti"),
        _d("noise_cancelling", "Noise cancelling", "bool", None, "noise cancelling", "noise cancellation", "anc", "active noise cancelling", "gurultu engelleme", "aktif gurultu engelleme"),
        _d("warranty_months", "Warranty (months)", "number", "months", "warranty", "garanti", "garanti suresi"),
        _d("brand", "Brand", "text", None, "brand", "manufacturer", "marka", "uretici"),
        _d("installment_available", "Installments available", "bool", None, "installment", "taksit", "taksit secenegi"),
    ]
}

_ALIAS_INDEX: dict[str, str] = {}
for _s in CANONICAL.values():
    _ALIAS_INDEX[fold(_s.key)] = _s.key
    _ALIAS_INDEX[fold(_s.label)] = _s.key
    for _a in _s.aliases:
        _ALIAS_INDEX[_a] = _s.key


def resolve_key(label: str) -> str | None:
    if label in CANONICAL:
        return label
    return _ALIAS_INDEX.get(fold(label))


# --------------------------------------------------------------------------- values

_TRUE = {"yes", "true", "evet", "var", "supported", "supports", "destekliyor", "mevcut", "included", "available", "✓", "✔", "y"}
_FALSE = {"no", "false", "hayir", "yok", "not supported", "desteklemiyor", "none", "n/a", "-", "✗", "✘", "n"}


def parse_bool(raw: Any) -> bool | None:
    if isinstance(raw, bool):
        return raw
    s = fold(str(raw)) if not isinstance(raw, str) or raw.strip() not in {"✓", "✔", "✗", "✘", "-"} else raw.strip()
    if s in _TRUE:
        return True
    if s in _FALSE:
        return False
    return None


_UNIT_RE = re.compile(rf"(?P<n>{_NUM})\s*(?P<u>[\"”″']|[a-zA-ZçğıöşüÇĞİÖŞÜ₺]+)?")


def _quantities(raw: str) -> list[tuple[float, str]]:
    out: list[tuple[float, str]] = []
    for m in _UNIT_RE.finditer(raw.replace("\u00a0", " ")):
        n = parse_number(m.group("n"))
        if n is None:
            continue
        out.append((n, fold(m.group("u") or "") if m.group("u") not in {'"', "”", "″", "'"} else "inch"))
    return out


def _convert(key: str, qty: list[tuple[float, str]]) -> float | None:
    if not qty:
        return None
    if key == "screen_size_in":
        for n, u in qty:
            if u in {"inch", "inches", "in", "inc", "inc ", "inç", "ic"}:
                return round(n, 1)
        for n, u in qty:
            if u == "cm":
                return round(n / 2.54, 1)
        n, u = qty[0]
        return round(n, 1) if u == "" and 10 <= n <= 120 else None
    if key == "weight_kg":
        n, u = qty[0]
        if u in {"g", "gr", "gram"}:
            return round(n / 1000, 3)
        if u in {"kg", "kilogram", ""}:
            return n
        if u in {"lb", "lbs"}:
            return round(n * 0.45359237, 3)
        return None
    if key in {"ram_gb", "storage_gb"}:
        n, u = qty[0]
        if u == "tb":
            return n * 1000
        if u in {"gb", "g", ""}:
            return n
        if u == "mb":
            return n / 1000
        return None
    if key == "price_try":
        n, u = qty[0]
        if u in {"", "tl", "try", "lira", "₺"}:
            return n
        return None  # foreign currency: do not convert silently
    if key == "battery_hours":
        n, u = qty[0]
        return n if u in {"", "h", "hr", "hrs", "hour", "hours", "saat"} else None
    if key == "refresh_rate_hz":
        return qty[0][0]
    if key == "warranty_months":
        n, u = qty[0]
        if u in {"year", "years", "yil", "yr"}:
            return n * 12
        return n
    return qty[0][0]


@dataclass(frozen=True)
class NormalizedSpec:
    key: str
    value: Any
    unit: str | None
    known: bool  # False when the label has no canonical definition


def normalize_value(key: str, raw: Any) -> Any | None:
    sd = CANONICAL.get(key)
    if isinstance(raw, bool):
        return raw if (sd is None or sd.vtype == "bool") else None
    if isinstance(raw, (int, float)):
        return float(raw) if (sd is None or sd.vtype == "number") else None
    text = str(raw).strip()
    if not text:
        return None
    vtype = sd.vtype if sd else None
    if key == "price_try" and re.search(r"[$€£]|\b(usd|eur|gbp|dollars?|euros?)\b", text, re.I):
        return None  # never convert currencies silently
    if vtype == "bool":
        return parse_bool(text)
    if vtype == "number":
        return _convert(key, _quantities(text))
    if vtype == "text":
        return re.sub(r"\s+", " ", text)
    # unknown attribute: keep a clean number if the whole value is numeric, otherwise text
    b = parse_bool(text)
    if b is not None:
        return b
    if re.fullmatch(rf"\s*{_NUM}\s*", text):
        return parse_number(text)
    return re.sub(r"\s+", " ", text)


def normalize_spec(label: str, raw: Any, unit: str | None = None) -> NormalizedSpec | None:
    key = resolve_key(label)
    known = key is not None
    key = key or snake(label)
    if not key:
        return None
    if unit and isinstance(raw, (int, float)) and not isinstance(raw, bool):
        raw = f"{raw} {unit}"
    value = normalize_value(key, raw)
    if value is None:
        return None
    sd = CANONICAL.get(key)
    return NormalizedSpec(key, value, sd.unit if sd else unit, known)


OFFER_KEYS = frozenset({"price_try"})
"""Attributes that are time-sensitive and may have several simultaneous values (one per seller)."""
