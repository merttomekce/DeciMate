"""Product identity matching: decides whether a piece of evidence belongs to a candidate.

Wrong-variant attachment is the failure we guard against (a 55" model's spec attached to
the 65" one), so ambiguity resolves to "different product".
"""

from __future__ import annotations

import re

from .normalization import fold

_STOP = {"tv", "smart", "inch", "inches", "in", "4k", "uhd", "led", "hd", "fhd", "the", "and", "with", "tv's", "televizyon", "akilli", "ekran", "cm", "gb", "ram", "ssd", "laptop", "notebook", "dizustu", "bilgisayar", "kulaklik", "headphones", "wireless"}


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", fold(text)) if t not in _STOP]


def model_tokens(*texts: str | None) -> set[str]:
    out: set[str] = set()
    for text in texts:
        for t in tokens(text or ""):
            if len(t) >= 4 and re.search(r"\d", t) and re.search(r"[a-z]", t):
                out.add(t)
    return out


def _sizes(toks: list[str]) -> set[str]:
    return {t for t in toks if t.isdigit() and 30 <= int(t) <= 100}


def identity_key(name: str, brand: str | None = None, model: str | None = None) -> str:
    models = sorted(model_tokens(model, name))
    if models:
        return models[0]
    return " ".join(sorted(set(tokens(f"{brand or ''} {name}"))))[:300]


def same_product(
    name_a: str,
    model_a: str | None,
    name_b: str,
    model_b: str | None,
    gtin_a: str | None = None,
    gtin_b: str | None = None,
) -> bool:
    ta, tb = tokens(name_a), tokens(name_b)
    sa, sb = _sizes(ta), _sizes(tb)
    if sa and sb and sa != sb:
        return False
    ga = re.sub(r"\D", "", gtin_a or "")
    gb = re.sub(r"\D", "", gtin_b or "")
    if len(ga) >= 8 and len(gb) >= 8:
        return ga == gb
    ma, mb = model_tokens(name_a, model_a), model_tokens(name_b, model_b)
    if ma and mb:
        for x in ma:
            for y in mb:
                if x == y or (min(len(x), len(y)) >= 5 and (x in y or y in x)):
                    return True
        return False
    if not ta or not tb:
        return False
    a, b = set(ta), set(tb)
    return len(a & b) / len(a | b) >= 0.75
