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
        _spec("connector", "Connector", "text", None, "connector", "port", "charging port", "interface", "konnektör", "konnektor", "bağlantı noktası", "giriş tipi", "şarj girişi", "sarj girisi", "usb-c", "type-c", "lightning"),
        _spec(
            "wearing_style",
            "Wearing style / form factor",
            "text",
            None,
            "wearing style",
            "ear placement",
            "headphone form factor",
            "fit type",
            "headphone type",
            "form factor",
            "form faktörü",
            "form faktoru",
            "kulaklık form faktörü",
            "kulaklik form faktoru",
            "kulak yerleştirme",
            "kulak yerlestirme",
            "kulaklığın kulağa yerleşimi",
            "kulakligin kulaga yerlesimi",
            "kulaklık tipi",
            "kulaklik tipi",
            "kullanım tipi",
            "kullanim tipi",
            "kulaklık türü",
            "kulaklik turu",
            "model türü",
            "model turu",
        ),
        _spec("comfort", "Comfort / fit", "text", None, "comfort", "fit", "tasarım"),
        _spec("microphone", "Microphone", "bool", None, "microphone", "mic", "mikrofon"),
        _spec("water_resistance", "Water resistance", "text", None, "water resistance", "ip rating", "suya dayanıklılık"),
        _spec("response_time", "Response time", "number", "ms", "response time", "tepki süresi", "tepki suresi"),
        _spec("ergonomics", "Ergonomics", "text", None, "ergonomics", "pivot", "yükseklik ayarı"),
        _spec("weight", "Weight", "number", "kg", "weight", "product weight", "ağırlık", "agirlik", "ürün ağırlığı", "ürünün ağırlığı", "urunun agirligi", "cihaz ağırlığı", "cihazın ağırlığı"),
        _spec("width", "Width", "number", "cm", "width", "genişlik", "genislik", "en"),
        _spec("height", "Height", "number", "cm", "height", "yükseklik", "yukseklik"),
        _spec("depth", "Depth", "number", "cm", "depth", "derinlik"),
        _spec("color", "Color", "text", None, "color", "colour", "renk", "rengi"),
        _spec("brand", "Brand", "text", None, "brand", "marka", "üretici", "uretici"),
        _spec("use", "Intended use", "text", None, "use", "use case", "usage", "kullanım", "kullanım amacı"),
        # Common retail metadata
        _spec("original_price", "Original price", "number", "TL", "original price", "list price", "eski fiyat", "indirimsiz fiyat", "compare at price"),
        _spec("discount_pct", "Discount", "number", "%", "discount", "discount percentage", "indirim", "indirim oranı", "indirim orani"),
        _spec("availability", "Availability", "text", None, "availability", "stock", "stock status", "stok durumu", "stok"),
        _spec("variants", "Available variants", "text", None, "variants", "available variants", "varyantlar", "seçenekler", "renk seçenekleri"),
        # Peripherals & general product specs
        _spec("switch_type", "Switch type", "text", None, "switch type", "switch", "switches", "anahtar tipi", "switch tipi"),
        _spec("keyboard_layout", "Keyboard layout", "text", None, "keyboard layout", "layout", "klavye düzeni", "klavye duzeni", "tuş dizilimi"),
        _spec("hot_swappable", "Hot-swappable", "bool", None, "hot-swappable", "hot swap", "hotswap"),
        # Cosmetics & skincare attributes
        _spec("shade", "Shade / color", "text", None, "shade", "shade/color", "tone", "renk tonu", "ton", "numara", "shade name"),
        _spec("skin_type", "Skin type", "text", None, "skin type", "suitable skin type", "cilt tipi", "uygun cilt tipi"),
        _spec("coverage", "Coverage", "text", None, "coverage", "coverage level", "kapatıcılık", "kapaticilik", "örtücülük", "ortuculuk"),
        _spec("finish", "Finish", "text", None, "finish", "makeup finish", "bitiş", "bitis", "surface finish"),
        _spec("product_form", "Product form", "text", None, "product form", "form", "texture", "formulation", "ürün formu", "urun formu", "formu", "yapı", "doku"),
        _spec("volume", "Volume / weight", "text", None, "volume", "net volume", "size", "net weight", "hacim", "miktar", "gramaj", "boyut ml"),
        _spec("spf", "SPF", "number", "SPF", "spf", "sun protection factor", "güneş koruma faktörü", "gunes korumasi", "güneş koruması"),
        _spec("ingredients", "Ingredients", "text", None, "ingredients", "key ingredients", "active ingredients", "içerik", "icerik", "içindekiler", "aktif içerik", "etken madde"),
        _spec("skin_concerns", "Suitable skin concerns", "text", None, "skin concerns", "skin concern", "target concerns", "cilt endişesi", "cilt problemi", "hedeflenen cilt sorunu", "etki"),
    )
}

_ALIAS_MAP: dict[str, str] = {
    alias: spec.key for spec in CANONICAL_ATTRIBUTES.values() for alias in spec.aliases
}

CATEGORY_ATTRIBUTES: dict[Category, tuple[str, ...]] = {
    "television": ("screen_inches", "resolution", "panel_type", "refresh_rate", "hdmi_2_1", "vrr", "hdr", "operating_system", "width", "color"),
    "laptop": ("processor", "gpu", "ram", "storage", "screen_inches", "refresh_rate", "battery_life", "weight", "operating_system", "color"),
    "smartphone": ("processor", "camera", "screen_inches", "display", "battery_capacity", "ram", "storage", "connectivity", "operating_system", "color"),
    "headphones": ("wearing_style", "noise_cancellation", "connectivity", "battery_life", "comfort", "weight", "microphone", "water_resistance", "color"),
    "monitor": ("screen_inches", "resolution", "panel_type", "refresh_rate", "response_time", "hdmi_2_1", "vrr", "hdr", "color"),
    "mechanical keyboard": ("switch_type", "connectivity", "keyboard_layout", "hot_swappable", "color", "brand"),
    "gaming keyboard": ("switch_type", "connectivity", "keyboard_layout", "hot_swappable", "color", "brand"),
    "keyboard": ("switch_type", "connectivity", "keyboard_layout", "hot_swappable", "color", "brand"),
    "foundation": ("shade", "skin_type", "coverage", "finish", "product_form", "volume", "spf", "ingredients", "skin_concerns", "brand"),
    "fondöten": ("shade", "skin_type", "coverage", "finish", "product_form", "volume", "spf", "ingredients", "skin_concerns", "brand"),
    "concealer": ("shade", "coverage", "finish", "skin_type", "product_form", "volume", "ingredients", "brand"),
    "kapatıcı": ("shade", "coverage", "finish", "skin_type", "product_form", "volume", "ingredients", "brand"),
    "mascara": ("shade", "product_form", "volume", "ingredients", "water_resistance", "brand"),
    "maskara": ("shade", "product_form", "volume", "ingredients", "water_resistance", "brand"),
    "lipstick": ("shade", "finish", "product_form", "volume", "ingredients", "brand"),
    "ruj": ("shade", "finish", "product_form", "volume", "ingredients", "brand"),
    "blush": ("shade", "finish", "product_form", "volume", "skin_type", "brand"),
    "allık": ("shade", "finish", "product_form", "volume", "skin_type", "brand"),
    "powder": ("shade", "finish", "coverage", "skin_type", "volume", "brand"),
    "pudra": ("shade", "finish", "coverage", "skin_type", "volume", "brand"),
    "skincare": ("skin_type", "skin_concerns", "product_form", "volume", "spf", "ingredients", "brand"),
    "skincare moisturizer": ("skin_type", "skin_concerns", "product_form", "volume", "spf", "ingredients", "brand"),
    "moisturizer": ("skin_type", "skin_concerns", "product_form", "volume", "spf", "ingredients", "brand"),
    "nemlendirici": ("skin_type", "skin_concerns", "product_form", "volume", "spf", "ingredients", "brand"),
    "makeup": ("shade", "skin_type", "coverage", "finish", "product_form", "volume", "spf", "ingredients", "brand"),
    "other": ("brand", "color", "weight"),
}

_EXACT_ONLY_ALIASES = {
    "screen", "display", "ekran", "form", "size", "tone", "etki", "renk", "doku", "yapı",
    "stock", "stok", "use", "switch", "layout", "spf", "numara", "bluetooth", "wireless",
    "kablosuz", "hdmi", "kamera", "pil", "batarya",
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
        # Generic nouns only identify a field when they are the entire label.
        # In particular, "Ekran Yansıtma" is not a screen-size observation, and
        # "Performans" is not a product form observation.
        if alias not in _EXACT_ONLY_ALIASES and len(alias) >= 4 and alias in text:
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


_TEXT_FINISH_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:semi[- ]?matte|yarı\s+mat|yari\s+mat)\b", re.IGNORECASE), "Semi-matte"),
    (re.compile(r"\b(?:natural\s+matte|doğal\s+mat|dogal\s+mat|soft\s+matte|kadifemsi\s+mat)\b", re.IGNORECASE), "Natural matte"),
    (re.compile(r"\b(?:matte|mat\s+bitiş\w*|mat\s+bitis\w*|mat\s+görünüm\w*|mat\s+gorunum\w*)\b", re.IGNORECASE), "Matte"),
    (re.compile(r"\b(?:dewy|ıslak\s+bitiş\w*|islak\s+bitis\w*)\b", re.IGNORECASE), "Dewy"),
    (re.compile(r"\b(?:satin|saten\s+bitiş\w*|saten\s+bitis\w*)\b", re.IGNORECASE), "Satin"),
    (re.compile(r"\b(?:radiant|luminous|ışıltılı\s+bitiş\w*|isiltili\s+bitis\w*|parlak\s+bitiş\w*)\b", re.IGNORECASE), "Radiant"),
)
_TEXT_COVERAGE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:full\s+coverage|high\s+coverage|yüksek\s+kapatıc\w*|yuksek\s+kapatic\w*|tam\s+kapatıc\w*)\b", re.IGNORECASE), "Full"),
    (re.compile(r"\b(?:medium\s+coverage|orta\s+kapatıc\w*|orta\s+kapatic\w*)\b", re.IGNORECASE), "Medium"),
    (re.compile(r"\b(?:sheer\s+coverage|light\s+coverage|hafif\s+kapatıc\w*|hafif\s+kapatic\w*|doğal\s+kapatıc\w*)\b", re.IGNORECASE), "Light"),
)
_TEXT_SKIN_TYPE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:all\s+skin\s+types|tüm\s+cilt\s+tipleri\w*|tum\s+cilt\s+tipleri\w*)\b", re.IGNORECASE), "All skin types"),
    (re.compile(r"\b(?:oily\s+skin|yağlı\s+cilt\w*|yagli\s+cilt\w*|yağlanma\s+karşıtı)\b", re.IGNORECASE), "Oily"),
    (re.compile(r"\b(?:dry\s+skin|kuru\s+cilt\w*)\b", re.IGNORECASE), "Dry"),
    (re.compile(r"\b(?:combination\s+skin|karma\s+cilt\w*)\b", re.IGNORECASE), "Combination"),
    (re.compile(r"\b(?:sensitive\s+skin|hassas\s+cilt\w*)\b", re.IGNORECASE), "Sensitive"),
)
_TEXT_FORM_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:liquid|likit|sıvı)\b", re.IGNORECASE), "Liquid"),
    (re.compile(r"\b(?:stick|stik)\b", re.IGNORECASE), "Stick"),
    (re.compile(r"\b(?:compact\s+powder|toz\s+pudra|kompakt|powder|pudra)\b", re.IGNORECASE), "Powder"),
    (re.compile(r"\b(?:cream|krem)\b", re.IGNORECASE), "Cream"),
    (re.compile(r"\b(?:serum)\b", re.IGNORECASE), "Serum"),
    (re.compile(r"\b(?:mousse|köpük|kopuk)\b", re.IGNORECASE), "Mousse"),
    (re.compile(r"\b(?:gel|jel)\b", re.IGNORECASE), "Gel"),
)
_TEXT_INGREDIENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:hyaluronic\s*acid|hyal[üu]ronik\s*asit)\b", re.IGNORECASE), "Hyaluronic acid"),
    (re.compile(r"\b(?:niacinamide|niasinamid)\b", re.IGNORECASE), "Niacinamide"),
    (re.compile(r"\b(?:salicylic\s*acid|salisilik\s*asit)\b", re.IGNORECASE), "Salicylic acid"),
    (re.compile(r"\b(?:vitamin\s*c|c\s*vitamini)\b", re.IGNORECASE), "Vitamin C"),
    (re.compile(r"\b(?:vitamin\s*e|e\s*vitamini)\b", re.IGNORECASE), "Vitamin E"),
    (re.compile(r"\b(?:retinol)\b", re.IGNORECASE), "Retinol"),
    (re.compile(r"\b(?:ceramide|seramid)\b", re.IGNORECASE), "Ceramide"),
    (re.compile(r"\b(?:glycerin|gliserin)\b", re.IGNORECASE), "Glycerin"),
    (re.compile(r"\b(?:collagen|kolajen)\b", re.IGNORECASE), "Collagen"),
)
_TEXT_CONCERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:hydration|moisturizing|nemlendirici|nem\s+desteği)\b", re.IGNORECASE), "Hydration"),
    (re.compile(r"\b(?:pore[- ]?blurring|gözenek\s+gizleyici|gözenek\s+karşıtı)\b", re.IGNORECASE), "Pores"),
    (re.compile(r"\b(?:acne|blemish|sivilce|akne\s+eğilimli)\b", re.IGNORECASE), "Blemish-prone"),
    (re.compile(r"\b(?:anti[- ]?aging|yaşlanma\s+karşıtı)\b", re.IGNORECASE), "Anti-aging"),
    (re.compile(r"\b(?:brightening|aydınlatıcı)\b", re.IGNORECASE), "Brightening"),
)
_TEXT_VOLUME_RE = re.compile(r"\b(\d+(?:[.,]\d+)?\s*(?:ml|fl\.?\s*oz|gr|g))\b", re.IGNORECASE)
_TEXT_SPF_RE = re.compile(r"\bSPF\s*(\d{1,3})\+?\b", re.IGNORECASE)
_TEXT_SHADE_RE = re.compile(r"(?:\bno\.?\s*[:#]?\s*([0-9]{1,3}[A-Za-z]?(?:\s+[A-Za-zÇĞİÖŞÜçğıöşü]+){0,2})|\b(?:shade|ton)\s*[:#]\s*([A-Za-z0-9ÇĞİÖŞÜçğıöşü\s-]{2,24}))", re.IGNORECASE)
_TEXT_SWITCH_RE = re.compile(r"\b(red|brown|blue|black|yellow|green|silver|linear|tactile|clicky|outemu|cherry|gateron|optical|optik|mekanik|mechanical)\s+switch(?:es)?\b", re.IGNORECASE)
_TEXT_LAYOUT_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:t[üu]rk[çc]e\s*q|turkish\s*q|tr\s*q|q\s*tr)\b", re.IGNORECASE), "Turkish Q"),
    (re.compile(r"\b(?:t[üu]rk[çc]e\s*f|turkish\s*f|tr\s*f)\b", re.IGNORECASE), "Turkish F"),
    (re.compile(r"\b(?:us\s*ansi|english\s*us|ingilizce\s*q|qwerty\s*us)\b", re.IGNORECASE), "English US"),
    (re.compile(r"\b(?:uk\s*iso)\b", re.IGNORECASE), "UK ISO"),
)
_TEXT_CONNECTOR_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:usb[\s-]*type[\s-]*c|usb[\s-]*c|type[\s-]*c)\b", re.IGNORECASE), "USB-C"),
    (re.compile(r"\blightning\b", re.IGNORECASE), "Lightning"),
    (re.compile(r"\bmicro[\s-]*usb\b", re.IGNORECASE), "Micro-USB"),
    (re.compile(r"\b3\.5\s*mm\b", re.IGNORECASE), "3.5 mm"),
)
_TEXT_WATER_NOT_RE = re.compile(r"\b(?:not\s+waterproof|non[- ]waterproof|su\s+ge[çc]irmez\s+de[ğg]il|ipx0)\b", re.IGNORECASE)
_TEXT_IP_RE = re.compile(r"\b(ip[x\d]\d)\b", re.IGNORECASE)
_TEXT_WATER_YES_RE = re.compile(r"\b(?:waterproof|su\s+ge[çc]irmez|water[- ]resistant|suya\s+dayan[ıi]kl[ıi])\b", re.IGNORECASE)
# Strip switch stems & brand/model names that accidentally contain standalone color words.
_COLOR_FALSE_CONTEXT_RE = re.compile(
    r"\b(?:(?:red|k[ıi]rm[ıi]z[ıi]|blue|mavi|brown|kahverengi|black|siyah|yellow|sar[ıi]|green|ye[şs]il|silver|g[üu]m[üu][şs]|white|beyaz)\s+switch(?:es)?|"
    r"redmi|redragon|redmagic|blackberry|blackshark|blackview|bluetooth|blu[- ]?ray|blue\s+yeti|greenwood|silverstone|goldmaster|whiteboard)\b",
    re.IGNORECASE,
)
_TEXT_COLOR_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:red|k[ıi]rm[ıi]z[ıi])\b", re.IGNORECASE), "Red"),
    (re.compile(r"\b(?:black|siyah)\b", re.IGNORECASE), "Black"),
    (re.compile(r"\b(?:white|beyaz)\b", re.IGNORECASE), "White"),
    (re.compile(r"\b(?:blue|mavi)\b", re.IGNORECASE), "Blue"),
    (re.compile(r"\b(?:green|ye[şs]il)\b", re.IGNORECASE), "Green"),
    (re.compile(r"\b(?:gray|grey|gri)\b", re.IGNORECASE), "Gray"),
    (re.compile(r"\b(?:silver|g[üu]m[üu][şs])\b", re.IGNORECASE), "Silver"),
    (re.compile(r"\b(?:pink|pembe)\b", re.IGNORECASE), "Pink"),
    (re.compile(r"\b(?:purple|mor)\b", re.IGNORECASE), "Purple"),
    (re.compile(r"\b(?:yellow|sar[ıi])\b", re.IGNORECASE), "Yellow"),
    (re.compile(r"\b(?:beige|bej)\b", re.IGNORECASE), "Beige"),
    (re.compile(r"\b(?:brown|kahverengi)\b", re.IGNORECASE), "Brown"),
)


def extract_structured_text_specs(title: str, description: str | None = None) -> list[tuple[str, str]]:
    """Deterministically extract explicitly stated specs from title/description without inventing missing data."""
    combined = " ".join(part for part in (title or "", description or "") if part).strip()
    if not combined:
        return []
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(label: str, value: str) -> None:
        if label not in seen and value:
            seen.add(label)
            found.append((label, value))

    for pat, val in _TEXT_FINISH_RULES:
        if pat.search(combined):
            add("Finish", val)
            break
    for pat, val in _TEXT_COVERAGE_RULES:
        if pat.search(combined):
            add("Coverage", val)
            break
    for pat, val in _TEXT_SKIN_TYPE_RULES:
        if pat.search(combined):
            add("Skin type", val)
            break
    for pat, val in _TEXT_FORM_RULES:
        if pat.search(combined):
            add("Product form", val)
            break
    vol = _TEXT_VOLUME_RE.search(combined)
    if vol:
        add("Volume / weight", " ".join(vol.group(1).split()))
    spf = _TEXT_SPF_RE.search(combined)
    if spf:
        spf_num = int(spf.group(1))
        if 1 <= spf_num <= 120:
            add("SPF", f"{spf_num} SPF")
    shade = _TEXT_SHADE_RE.search(title or "")
    if shade:
        shade_val = (shade.group(1) or shade.group(2) or "").strip(" ,;-")
        if shade_val and len(shade_val) <= 32:
            add("Shade / color", shade_val)
    ings = [label for pat, label in _TEXT_INGREDIENTS if pat.search(combined)]
    if ings:
        add("Ingredients", ", ".join(ings[:6]))
    concerns = [label for pat, label in _TEXT_CONCERNS if pat.search(combined)]
    if concerns:
        add("Suitable skin concerns", ", ".join(concerns[:4]))

    # General electronics / keyboard / headphone facts explicitly stated in product titles
    if re.search(r"\b(?:kulak[\s-]*i[çc]i|in[\s-]*ear|ear[\s-]*buds?|tws)\b", combined, re.IGNORECASE):
        add("Wearing style / form factor", "In-ear")
    elif re.search(r"\b(?:kulak[\s-]*[üu]st[üu]|kulak\s+[üu]zerinde|over[\s-]*ear|kafa\s+bantl[ıi])\b", combined, re.IGNORECASE):
        add("Wearing style / form factor", "Over-ear")
    elif re.search(r"\bon[\s-]*ear\b", combined, re.IGNORECASE):
        add("Wearing style / form factor", "On-ear")

    if re.search(r"\b(?:kablosuz|wireless)\b", combined, re.IGNORECASE):
        if re.search(r"\bbluetooth\b", combined, re.IGNORECASE):
            add("Connectivity", "Wireless / Bluetooth")
        else:
            add("Connectivity", "Wireless")
    elif re.search(r"\bbluetooth\b", combined, re.IGNORECASE):
        add("Connectivity", "Bluetooth")
    elif re.search(r"\b(?:kablolu|wired)\b", combined, re.IGNORECASE):
        add("Connectivity", "Wired")

    sw = _TEXT_SWITCH_RE.search(combined)
    if sw:
        add("Switch type", f"{sw.group(1).capitalize()} switch")
    elif re.search(r"\b(?:mekanik|mechanical)\b", combined, re.IGNORECASE) and re.search(r"\b(?:klavye|keyboard)\b", combined, re.IGNORECASE):
        add("Switch type", "Mechanical")
    if re.search(r"\bhot[- ]?swap\w*\b", combined, re.IGNORECASE):
        add("Hot-swappable", "Yes")
    for pat, val in _TEXT_LAYOUT_RULES:
        if pat.search(combined):
            add("Keyboard layout", val)
            break
    for pat, val in _TEXT_CONNECTOR_RULES:
        if pat.search(combined):
            add("Connector", val)
            break
    if _TEXT_WATER_NOT_RE.search(combined):
        add("Water resistance", "Not waterproof")
    elif ip_m := _TEXT_IP_RE.search(combined):
        add("Water resistance", ip_m.group(1).upper())
    elif _TEXT_WATER_YES_RE.search(combined):
        add("Water resistance", "Waterproof")
    color_safe = _COLOR_FALSE_CONTEXT_RE.sub(" ", title or "")
    for pat, val in _TEXT_COLOR_RULES:
        if pat.search(color_safe):
            add("Color", val)
            break
    return found
