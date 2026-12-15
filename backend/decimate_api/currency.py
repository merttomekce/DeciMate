"""Convert explicitly denominated budgets before applying the existing TRY rules."""
import re
from datetime import date
from decimal import Decimal, DecimalException
from functools import lru_cache
from time import time
from xml.etree import ElementTree

import httpx

from .budget_intent import _AMOUNT, _THOUSANDS, decimal_amount, normalized

ECB_FEED = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
_CODES = {"$": "USD", "dolar": "USD", "dollar": "USD", "dollars": "USD",
          "€": "EUR", "euro": "EUR", "avro": "EUR", "£": "GBP", "sterlin": "GBP",
          "pound": "GBP", "pounds": "GBP", "sterling": "GBP"}
_UNIT = r"(?:usd|eur|gbp|chf|cad|aud|jpy|dollars?|dolar|euro|avro|sterlin[g]?|pounds?|[$€£])"
_FOREIGN = re.compile(
    rf"(?<![\w.,])(?:(?P<prefix>{_UNIT})\s*)?"
    rf"(?:(?P<low>{_AMOUNT})\s*(?:[-–—]|ile\b|to\b)\s*)?"
    rf"(?P<amount>{_AMOUNT})\s*(?P<suffix>{_UNIT})(?![a-z])"
    rf"|(?<!\w)(?P<before>{_UNIT})\s*(?P<value>{_AMOUNT})(?!\w)"
)


@lru_cache(maxsize=1)
def _rates(hour: int) -> tuple[date, dict[str, Decimal]]:
    response = httpx.get(ECB_FEED, timeout=5)
    response.raise_for_status()
    root = ElementTree.fromstring(response.content)
    day = root.find(".//*[@time]")
    if day is None:
        raise ValueError("Missing rate date")
    rates = {node.attrib["currency"]: Decimal(node.attrib["rate"]) for node in day}
    rates["EUR"] = Decimal(1)
    return date.fromisoformat(day.attrib["time"]), rates


class ConversionUnavailable(ValueError):
    pass


def convert_budget(message: str) -> tuple[str, str | None]:
    text = normalized(message)
    if not _FOREIGN.search(text):
        return message, None
    notes = []
    try:
        day, rates = _rates(int(time() // 3600))

        def convert(match: re.Match) -> str:
            unit = match["suffix"] or match["before"]
            code = _CODES.get(unit, unit.upper())
            rate = rates["TRY"] / rates[code]
            raw = match["amount"] or match["value"]
            amounts = [decimal_amount(raw)]
            if match["low"]:
                amounts.insert(0, decimal_amount(match["low"], shared_thousands=bool(re.search(_THOUSANDS, raw))))
            converted = [int((value * rate).to_integral_value()) for value in amounts]
            if not all(0 < value <= 100_000_000 for value in converted):
                raise ValueError("Budget outside supported range")
            original = "–".join(format(v, "f") for v in amounts)
            result = "–".join(map(str, converted)) + " TL"
            notes.append(f"{original} {code} ≈ {result} (1 {code} ≈ {rate:.4f} TL)")
            return result

        converted = _FOREIGN.sub(convert, text)
        return converted, ", ".join(notes) + f" · ECB {day.isoformat()}"
    except (httpx.HTTPError, ElementTree.ParseError, DecimalException, KeyError, ValueError) as exc:
        raise ConversionUnavailable from exc
