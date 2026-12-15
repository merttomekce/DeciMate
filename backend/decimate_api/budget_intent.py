import re
from dataclasses import dataclass
from decimal import Decimal

_NUMBER = r"\d+(?:[.,\s]\d{3})*(?:[.,]\d{1,2})?"
_THOUSAND_SUFFIX = r"(?:k|bin(?:['’]?[ei])?)"
_THOUSANDS = rf"\s*{_THOUSAND_SUFFIX}\b"
_AMOUNT = rf"{_NUMBER}(?:{_THOUSANDS})?"
_CURRENCY = r"(?:₺|\b(?:tl|try|lira)\b)"
_MONEY = re.compile(rf"(?<![\w.,])(?:(?P<before>{_AMOUNT})\s*{_CURRENCY}|{_CURRENCY}\s*(?P<after>{_AMOUNT}))")
_RANGE = re.compile(
    rf"(?<![\w.,])(?P<lower>{_AMOUNT})\s*(?:{_CURRENCY}\s*)?"
    rf"(?:[-–—]|ile\b|to\b)\s*(?P<upper>{_AMOUNT})\s*{_CURRENCY}",
)
_BUDGET_CONTEXT = re.compile(r"\b(?:budget|bütçe\w*|butce\w*|fiyat\w*|harca\w*)\b")
_REPLY_AMOUNT = re.compile(rf"(?<![\w.,]){_NUMBER}{_THOUSANDS}")
_INTENT = re.compile(
    r"(?P<floor>\b(?:min(?:imum)?|at least|from|no less than|en az|asgari|alt sınır)\b)|"
    r"(?P<ceiling>\b(?:max(?:imum)?|at most|up to|under|below|less than|no more than|en fazla|en çok|en cok|üst sınır|aşmasın|geçmesin)\b)|"
    r"(?P<target>\b(?:around|about|approximately|civarı|civari|yaklaşık|yaklasik|tercihen|preferably)\b)"
)
_NO_MAXIMUM = re.compile(
    r"\b(?:no (?:(?:budget|price|upper) )?limit|no (?:price|budget) cap|no maximum|any budget|"
    r"unlimited budget|budget (?:doesn.t|does not) matter|üst sınır yok|"
    r"(?:bütçe|fiyat) sınır(?:ı|ım)? yok|bütçem? sınırsız|bütçe önemli değil|sınır yok|henüz karar vermedim)\b"
)
_SUFFIXES = re.compile(
    r"^\s*(?:(?P<floor>['’]?(?:den|dan)\s+(?:(?:az|aşağı)\s+olmasın|başlayan)|"
    r"(?:and\s+up|ve\s+(?:üstü|üzeri))\b|min(?:imum)?\b(?!\s+\d)|\+)|"
    r"(?P<target>civarı\b|civari\b|around\b)|(?P<ceiling>['’]?(?:yi|yı|i|ı)?\s*(?:aşmasın|geçmesin)\b))"
)


@dataclass(frozen=True)
class BudgetIntent:
    floor: int | None = None
    ceiling: int | None = None
    target: int | None = None
    no_maximum: bool = False
    ambiguous: bool = False


def normalized(text: str) -> str:
    return text.casefold().replace("i̇", "i")


def decimal_amount(raw: str, *, shared_thousands: bool = False) -> Decimal:
    amount = re.sub(r"\s", "", raw)
    suffix = re.search(_THOUSAND_SUFFIX + "$", amount)
    multiplier = 1_000 if suffix else 1
    if suffix:
        amount = amount[:suffix.start()]
    pieces = re.split(r"[.,]", amount)
    if len(pieces) > 1 and len(pieces[-1]) <= 2:
        amount = "".join(pieces[:-1]) + "." + pieces[-1]
    else:
        amount = "".join(pieces)
    number = Decimal(amount)
    if shared_thousands and multiplier == 1 and number < 1_000:
        multiplier = 1_000
    return number * multiplier


def _value(raw: str, *, shared_thousands: bool = False) -> int | None:
    value = int(decimal_amount(raw, shared_thousands=shared_thousands))
    return value if 0 < value <= 100_000_000 else None


def read_budget(message: str, *, reply: bool = False) -> BudgetIntent:
    text = normalized(message)
    no_maximum = bool(_NO_MAXIMUM.search(text)) or (reply and text.strip(".!? ") in {
        "fark etmez", "it doesn't matter", "bilmiyorum", "emin değilim", "kararsızım", "bütçem yok",
        "sınır koymayalım", "geç", "atla", "skip", "not sure", "i don't know", "no preference",
    })
    matched_range = _RANGE.search(text)
    if matched_range:
        upper = _value(matched_range["upper"])
        lower = _value(matched_range["lower"], shared_thousands=bool(re.search(_THOUSANDS, matched_range["upper"])))
        if lower is not None and upper is not None and lower <= upper and not no_maximum:
            return BudgetIntent(floor=lower, ceiling=upper)
        return BudgetIntent(ambiguous=True)

    matches = list(_MONEY.finditer(text))
    if not matches and (reply or _BUDGET_CONTEXT.search(text)):
        standalone = re.fullmatch(_AMOUNT, text.strip().rstrip(".!?"))
        fallback = standalone or _REPLY_AMOUNT.search(text)
        if fallback:
            matches = [fallback]
    values: dict[str, int] = {}
    last_end = 0
    for index, match in enumerate(matches):
        amount = (match.groupdict().get("before") or match.groupdict().get("after") or match[0])
        value = _value(amount)
        if value is None:
            continue
        before = re.split(r"[;!?.\n]", text[last_end:match.start()])[-1]
        markers = [marker for marker in _INTENT.finditer(before) if not any(char.isdecimal() for char in before[marker.end():])]
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        suffix = _SUFFIXES.match(text[match.end():end])
        kind = suffix.lastgroup if suffix else markers[-1].lastgroup if markers else "ceiling"
        if kind is None or (kind in values and values[kind] != value):
            return BudgetIntent(ambiguous=True)
        values[kind] = value
        last_end = match.end()
    floor, ceiling = values.get("floor"), values.get("ceiling")
    if floor is not None and ceiling is not None and floor > ceiling:
        return BudgetIntent(floor=floor, ambiguous=True)
    return BudgetIntent(floor, None if no_maximum else ceiling, values.get("target"), no_maximum)
