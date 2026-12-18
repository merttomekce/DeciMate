"""Category-aware attribute registry, multilingual aliases, and unit normalization."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from ..budget_intent import normalized
from ..research_models import Category


@dataclass(frozen=True)
class AttributeSpec:
    key: str
    label: str
    value_type: str  # number | bool | text
    unit: str | None
    aliases: tuple[str, ...]


def _spec(key: str, label: str, value_type: str, unit: str | None, *aliases: str) -> AttributeSpec:
    folded_aliases = tuple(dict.fromkeys(normalized(a) for a in (key, key.replace("_", " "), label, *aliases)))
    return AttributeSpec(key=key, label=label, value_type=value_type, unit=unit, aliases=folded_aliases)


CANONICAL_ATTRIBUTES: dict[str, AttributeSpec] = {
    item.key: item
    for item in (
        _spec("price_try", "Price", "number", "TL", "price", "fiyat", "satış fiyatı", "satis fiyati", "price try"),
        _spec(
            "screen_inches",
            "Screen size",
            "number",
            "in",
            "screen",
            "screen size",
            "display size",
            "diagonal",
            "ekran boyutu",
            "ekran boyu",
            "ekran ebatı",
            "ekran ebati",
            "ekran",
            "display",
        ),
        _spec(
            "refresh_rate",
            "Refresh rate",
            "number",
            "Hz",
            "refresh rate",
            "screen refresh frequency",
            "native refresh rate",
            "panel refresh rate",
            "yenileme hızı",
            "yenileme hizi",
            "ekran yenileme hızı",
            "ekran yenileme hizi",
            "ekran yenileme frekansı",
            "ekran yenileme frekansi",
            "tazeleme hızı",
            "tazeleme hizi",
        ),
        _spec(
            "panel_type",
            "Panel technology",
            "text",
            None,
            "panel type",
            "panel technology",
            "display type",
            "display technology",
            "ekran tipi",
            "ekran teknolojisi",
            "görüntü teknolojisi",
            "goruntu teknolojisi",
            "panel tipi",
            "panel teknolojisi",
        ),
        _spec(
            "resolution",
            "Resolution",
            "text",
            None,
            "resolution",
            "screen resolution",
            "resolution class",
            "çözünürlük",
            "cozunurluk",
            "çözünürlük formatı",
            "cozunurluk formati",
            "ekran çözünürlüğü",
            "ekran cozunurlugu",
        ),
        _spec("hdmi_2_1", "HDMI 2.1", "bool", None, "hdmi 2.1", "hdmi 2.1 support", "hdmi 2.1 desteği", "hdmi 2.1 destegi", "hdmi"),
        _spec("vrr", "VRR", "bool", None, "vrr", "variable refresh rate", "değişken yenileme hızı", "degisken yenileme hizi"),
        _spec("hdr", "HDR support", "text", None, "hdr", "hdr support", "hdr formats", "hdr desteği", "hdr destegi", "dolby vision"),
        _spec("operating_system", "Operating system", "text", None, "os", "operating system", "işletim sistemi", "isletim sistemi"),
        _spec(
            "processor",
            "Processor",
            "text",
            None,
            "cpu",
            "processor",
            "chipset",
            "işlemci",
            "islemci",
            "işlemci modeli",
            "islemci modeli",
            "işlemci tipi",
            "yonga seti",
        ),
        _spec(
            "gpu",
            "GPU",
            "text",
            None,
            "gpu",
            "graphics",
            "graphics card",
            "ekran kartı",
            "ekran karti",
            "ekran kartı modeli",
            "grafik işlemci",
            "grafik islemci",
        ),
        _spec(
            "ram",
            "RAM",
            "number",
            "GB",
            "ram",
            "memory",
            "ram capacity",
            "bellek",
            "ram bellek",
            "ram kapasitesi",
            "sistem belleği",
            "sistem bellegi",
        ),
        _spec(
            "storage",
            "Storage",
            "number",
            "GB",
            "storage",
            "ssd",
            "ssd capacity",
            "internal storage",
            "depolama",
            "depolama kapasitesi",
            "dahili hafıza",
            "dahili hafiza",
            "dahili depolama",
            "ssd kapasitesi",
        ),
        _spec("display", "Display", "text", None, "display", "screen tech", "ekran özellikleri", "ekran ozellikleri"),
        _spec(
            "battery_life",
            "Battery life",
            "number",
            "h",
            "battery life",
            "playtime",
            "pil ömrü",
            "pil omru",
            "batarya ömrü",
            "batarya omru",
            "kullanım süresi",
            "kullanim suresi",
        ),
        _spec(
            "battery_capacity",
            "Battery capacity",
            "number",
            "mAh",
            "battery capacity",
            "battery",
            "pil kapasitesi",
            "batarya kapasitesi",
            "batarya",
            "pil gücü",
        ),
        _spec("camera", "Camera", "text", None, "camera", "main camera", "rear camera", "kamera", "ana kamera", "arka kamera", "kamera çözünürlüğü"),
        _spec("noise_cancellation", "Noise cancellation", "bool", None, "anc", "noise cancellation", "noise cancelling", "active noise cancellation", "gürültü engelleme", "aktif gürültü engelleme"),
        _spec("connectivity", "Connectivity", "text", None, "connectivity", "connection", "wireless", "bluetooth", "bağlantı", "baglanti", "kablosuz"),
        _spec("comfort", "Comfort / fit", "text", None, "comfort", "fit", "form factor", "tasarım", "kullanım tipi", "kulaklık tipi"),
        _spec("microphone", "Microphone", "bool", None, "microphone", "mic", "mikrofon"),
        _spec("water_resistance", "Water resistance", "text", None, "water resistance", "ip rating", "suya dayanıklılık"),
        _spec("response_time", "Response time", "number", "ms", "response time", "tepki süresi", "tepki suresi"),
        _spec("ergonomics", "Ergonomics", "text", None, "ergonomics", "pivot", "yükseklik ayarı"),
        _spec("weight", "Weight", "number", "kg", "weight", "product weight", "ağırlık", "agirlik", "ürün ağırlığı", "cihaz ağırlığı"),
        _spec("width", "Width", "number", "cm", "width", "genişlik", "genislik", "en"),
        _spec("height", "Height", "number", "cm", "height", "yükseklik", "yukseklik"),
        _spec("depth", "Depth", "number", "cm", "depth", "derinlik"),
        _spec("color", "Color", "text", None, "color", "colour", "renk", "rengi"),
        _spec("brand", "Brand", "text", None, "brand", "marka", "üretici", "uretici"),
        _spec("use", "Intended use", "text", None, "use", "use case", "usage", "kullanım", "kullanım amacı"),
    )
}

_ALIAS_MAP: dict[str, str] = {
    alias: spec.key for spec in CANONICAL_ATTRIBUTES.values() for alias in spec.aliases
}

CATEGORY_ATTRIBUTES: dict[Category, tuple[str, ...]] = {
    "television": ("screen_inches", "resolution", "panel_type", "refresh_rate", "hdmi_2_1", "vrr", "hdr", "operating_system", "width", "color"),
    "laptop": ("processor", "gpu", "ram", "storage", "screen_inches", "refresh_rate", "battery_life", "weight", "operating_system", "color"),
    "smartphone": ("processor", "camera", "screen_inches", "display", "battery_capacity", "ram", "storage", "connectivity", "operating_system", "color"),
    "headphones": ("noise_cancellation", "connectivity", "battery_life", "comfort", "weight", "microphone", "water_resistance", "color"),
    "monitor": ("screen_inches", "resolution", "panel_type", "refresh_rate", "response_time", "hdmi_2_1", "vrr", "hdr", "color"),
    "other": ("brand", "color", "weight"),
}

_TRUE_WORDS = {"yes", "true", "var", "evet", "destekliyor", "mevcut", "supported", "1", "on", "aktif"}
_FALSE_WORDS = {"no", "false", "yok", "hayır", "hayir", "desteklemiyor", "none", "0", "off"}
_NUM_UNIT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*([a-zA-ZçğıöşüÇĞİÖŞÜ\"″]+)?")


def canonical_attribute_key(raw_name: str) -> str | None:
    text = " ".join(normalized(raw_name).strip().split())
    if text in CANONICAL_ATTRIBUTES:
        return text
    if text in _ALIAS_MAP:
        return _ALIAS_MAP[text]
    for alias, key in _ALIAS_MAP.items():
        # These generic nouns only identify a field when they are the entire label.
        # In particular, "Ekran Yansıtma" is not a screen-size observation.
        if alias not in {"screen", "display", "ekran"} and len(alias) >= 4 and alias in text:
            return key
    return None


def attribute_display_label(key: str) -> str:
    spec = CANONICAL_ATTRIBUTES.get(key)
    if spec:
        return spec.label
    return key.replace("_", " ").capitalize()


def category_attributes(category: Category) -> tuple[str, ...]:
    return CATEGORY_ATTRIBUTES.get(category, CATEGORY_ATTRIBUTES["other"])


def parse_bool_text(raw_value: str) -> bool | None:
    text = " ".join(normalized(raw_value).strip().split())
    if not text:
        return None
    if text in _TRUE_WORDS:
        return True
    if text in _FALSE_WORDS:
        return False
    return None


def normalize_attribute_value(key: str, raw_value: str) -> tuple[str, float | str | bool | None, str | None]:
    """Normalize a raw scraped value into (display_text, typed_scalar, unit) without discarding meaning."""
    cleaned = " ".join(str(raw_value).strip().split())
    if not cleaned:
        return "", None, None
    spec = CANONICAL_ATTRIBUTES.get(key)
    if spec is None:
        return cleaned, cleaned, None

    if spec.value_type == "bool":
        parsed_bool = parse_bool_text(cleaned)
        if parsed_bool is True:
            return "Yes", True, None
        if parsed_bool is False:
            return "No", False, None
        if key == "hdmi_2_1" and "2.1" in cleaned:
            return "Yes", True, None
        return cleaned, cleaned, None

    if spec.value_type == "number":
        match = _NUM_UNIT_RE.search(cleaned.replace(",", "."))
        if match:
            try:
                num = Decimal(match.group(1))
            except InvalidOperation:
                num = None
            raw_unit = normalized(match.group(2) or "").strip(" .")
            if num is not None:
                if key == "weight" and raw_unit == "g":
                    num = num / Decimal(1000)
                    unit = "kg"
                elif key == "storage" and raw_unit == "tb":
                    num = num * Decimal(1000)
                    unit = "GB"
                elif key in {"width", "height", "depth"} and raw_unit == "mm":
                    num = num / Decimal(10)
                    unit = "cm"
                elif key == "screen_inches" and raw_unit == "cm" and "/" not in cleaned:
                    num = (num / Decimal("2.54")).quantize(Decimal("0.1"))
                    unit = "in"
                else:
                    unit = spec.unit
                scalar = float(num)
                if scalar > 0:
                    display_num = f"{scalar:g}"
                    display = f"{display_num} {unit}".strip() if unit else display_num
                    return display, scalar, unit
    return cleaned, cleaned, spec.unit
