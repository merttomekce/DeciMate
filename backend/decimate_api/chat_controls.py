"""Explicit shopping controls that can be resolved without a model call."""
import re
from typing import Literal

from sqlalchemy.engine import Engine

from .budget_intent import normalized
from .decisions import confirm_brief
from .listings import refresh_offers
from .needs_analysis import asks_for_advice, record_advice
from .research_adapters import extract_demo_brief
from .research_models import Requirement, Research

_USED_TR = re.compile(r"\b(?:(?:ikinci|2(?:nci)?)\s*\.?\s*el(?:den|lere|leri|e|ini|in|de|i)?|kullanilmis\w*|az kullanilmis)\b")
_USED_EN = re.compile(r"\b(?:second[\s-]*hand|pre[\s-]*(?:owned|loved)|previously owned|used(?!\s+(?:to|for|by|in)\b))\b")
_ONLY = re.compile(r"\b(?:sadece|yalnizca|sirf|only|exclusively|strictly)\b")
_NEW = re.compile(r"\b(?:sifir|yeni|new|retail|store)\b")
_INCLUDE = re.compile(
    r"\b(?:da|de|dahi|olabilir|olur|dahil|ekle\w*|fark etmez|hem|also|too|both|as well|"
    r"include|including|either|open to|would consider|don't mind|fine with|is fine|is ok)\b"
)
_EXCLUDE_BEFORE = re.compile(
    r"\b(?:exclude|avoid|without|skip|no|not|never|(?:don't|dont|do not|wouldn't) "
    r"(?:want|show|include|consider|buy))(?:\s+(?:any|a|the|to|buy|me|something|anything|is|that's))*\s*$"
)
_EXCLUDE_AFTER = re.compile(
    r"^[^,;.!?]{0,45}\b(?:istemiyorum|istemem|olmasin|haric|gosterme|bakma|dusunmuyorum|tercih etmiyorum|degil|not for me)\b"
)
_DISCUSSION = re.compile(
    r"\b(?:which|why|compare|better|worth|safe|risk\w*|shortlist|save|select|choose|"
    r"hangisi\w*|neden|karsilastir\w*|mantikli|guvenli|kaydet|sec|avantaj\w*|dezavantaj\w*)\b"
)
_KEEP = re.compile(
    r"\b(?:degistirmek istemiyorum|degistirme(?:yelim)?|degisiklik (?:istemiyorum|yok|yapmayalim)|"
    r"ayni (?:kalsin|sekilde devam)|boyle kalsin|vazgectim|fikrimi degistirmedim|"
    r"(?:don.t|do not) (?:want to )?change|no changes?|keep (?:it|everything|them)(?: the same| as is)?|"
    r"nothing to change|never mind|nevermind)\b"
)


def _plain(text: str) -> str:
    return normalized(text).replace("’", "\x27").replace("‑", "-").translate(str.maketrans("çğıöşü", "cgiosu")).strip()


def source_choice(message: str) -> Literal["used", "other", "all"] | None:
    text = _plain(message)
    used = _USED_TR.search(text) or _USED_EN.search(text)
    if used:
        if _DISCUSSION.search(text) or asks_for_advice(message):
            return None
        before, after = text[:used.start()], text[used.end():]
        if re.search(r"\b(?:not only|don't mind|do not mind|dont mind)\b", before):
            return "all"
        if re.search(r"\b(?:sifir|yeni)\s+(?:degil|istemiyorum)|\binstead of new\b", text):
            return "used"
        if _EXCLUDE_BEFORE.search(before) or _EXCLUDE_AFTER.search(after):
            return "other"
        if _ONLY.search(text):
            return "used"
        return "all" if _INCLUDE.search(text) or _NEW.search(text) else "used"
    if _NEW.search(text) and _ONLY.search(text):
        return "other"
    if re.fullmatch(r"(?:tum kaynaklar\w*|hepsini|ikisini de|all sources|both)(?: goster)?[.!?]*", text):
        return "all"
    return None


def apply_brand_control(research: Research, message: str) -> bool:
    """Only intercept standalone directives naming a brand from the current results."""
    if not research.confirmed or research.pending_brief or research.follow_up:
        return False
    text = _plain(message).rstrip("! .")
    if text in {"marka fark etmez", "marka onemli degil", "tum markalari goster", "any brand", "show all brands"}:
        brand = None
    else:
        names = {_plain(c.brand): c.brand for c in research.candidates if c.brand}
        for candidate in research.candidates:
            for fact in candidate.attributes:
                if fact.verification == "verified" and (fact.key == "brand" or _plain(fact.name) in {"brand", "marka"}):
                    names[_plain(fact.value)] = fact.value
        match = re.fullmatch(
            r"(?:(?:sadece|yalnizca|only|show only|show me only) (.+?)(?: marka)?(?: olsun| kalsin| goster| istiyorum)?"
            r"|(.+?)(?: marka)? (?:disindaki|haricindeki) (?:tum |butun )?(?:secenekleri|markalari|urunleri) (?:ele|eleyelim|kaldir)"
            r"|(.+?) only)", text,
        )
        if not match:
            return False
        brand = names.get(next(group for group in match.groups() if group))
        if not brand:
            return False

    requirements = [r for r in research.brief.requirements if r.name != "Brand"]
    if brand:
        if len(requirements) >= 20:
            return False
        requirements.append(Requirement(name="Brand", value=brand, required=True))
    tr = not re.search(r"\b(?:only|show|any)\b", text)
    confirm_brief(research, research.brief.model_copy(update={"requirements": requirements}))
    if brand:
        reply = f"Yalnızca {brand} ürünlerini gösteriyorum." if tr else f"Showing only {brand} products."
    else:
        reply = "Marka sınırını kaldırdım." if tr else "I removed the brand filter."
    record_advice(research, message, reply)
    return True


def apply_control(engine: Engine, research: Research, owner: str, message: str) -> bool:
    if apply_brand_control(research, message):
        return True
    text = _plain(message)
    tr = bool(_USED_TR.search(text) or re.search(r"\b(?:ikinci|2\s*\.?\s*el|sifir|sadece|degis\w*|ayni|boyle|vazgectim|hayir|tum|hepsini|ikisini)\b", text))
    source = source_choice(message)
    if source:
        research.result_source = source
    if not source and (_KEEP.search(text) or (research.confirmed and
            text.strip(".! ") in {"hayir", "yok", "no", "nothing", "hicbir sey"})):
        if research.confirmed:
            research.pending_brief = None
            research.needs_field = research.follow_up = None
            research.budget_clarification = False
        record_advice(research, message, "Tamam, arama kriterlerin aynı kaldı." if tr else "I kept your current requirements.")
        return True
    if not source:
        return False
    # Preserve changes in mixed requests, regardless of how the user phrased the source request.
    remainder = _USED_TR.sub("", _USED_EN.sub("", text))
    details = extract_demo_brief(message)
    if (re.search(r"\d|[$€£₺]", remainder) or details.requirements or details.use_cases
            or details.preferences or details.category not in ("other", research.brief.category)):
        return False
    return respond_to_source(engine, research, owner, message, tr)


def respond_to_source(engine: Engine, research: Research, owner: str, message: str, tr: bool) -> bool:
    source = research.result_source
    if not research.confirmed:
        reply = "Kaynak tercihini kaydettim." if tr else "I saved your source preference."
    elif source == "other":
        reply = "İkinci el ilanlarını gizledim." if tr else "I hid second-hand listings."
    else:
        refresh_offers(engine, research, owner, message)
        offers = [c for c in research.candidates if c.listing_id and not c.withdrawn and c.status != "eliminated"]
        if offers:
            pending = sum(c.status == "pending" for c in offers)
            reply = (f"{len(offers)} ikinci el ilanı buldum. " if tr else f"Found {len(offers)} second-hand offer(s). ")
            if pending:
                reply += f"{pending} ilan doğrulama bekliyor. " if tr else f"{pending} need verification. "
            if source == "used":
                reply += "Yalnızca ikinci el ilanlarını gösteriyorum." if tr else "Showing only second-hand listings."
            else:
                reply += "Mağaza sonuçlarını da korudum." if tr else "I kept the store results too."
        else:
            reply = ("Şu an kriterlerine uygun ikinci el ilanı bulamadım." if tr else
                     "There are no matching second-hand listings right now.")
    record_advice(research, message, reply)
    return True
