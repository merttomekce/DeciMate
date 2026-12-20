"""Dynamic search endpoint and page filter discovery (category-independent, robots-aware)."""

from __future__ import annotations

import html as html_lib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from ..budget_intent import normalized
from .html_parse import extract_jsonld_objects

_SEARCH_INPUT_NAMES = {"q", "query", "k", "s", "search", "keyword", "keywords", "arama", "text", "term", "searchterm"}
_FACET_URL_RE = re.compile(
    r"(?:\brh=|filters\[|filter\.|prefn\d*=|facet|brand=|marka=|fiyat|price|low-price=|high-price=|renk|color|baglanti|connectivity|switch)",
    re.I,
)
_GROUP_SYNONYMS: dict[str, tuple[str, ...]] = {
    "brand": ("brand", "marka", "markalar", "vendor", "üretici"),
    "color": ("color", "colour", "renk", "renkler"),
    "connectivity": ("connectivity", "connection", "bağlantı", "baglanti", "iletişim"),
    "switch_type": ("switch", "anahtar", "switch tipi", "anahtar tipi"),
    "price": ("price", "fiyat", "fiyat aralığı", "fiyat araligi"),
    "finish": ("finish", "bitiş", "bitis", "görünüm"),
    "coverage": ("coverage", "kapatıcılık", "kapaticilik"),
    "skin_type": ("skin type", "cilt tipi"),
    "shade": ("shade", "ton", "numara", "renk tonu"),
    "spf": ("spf", "güneş koruması", "gunes korumasi"),
    "availability": ("stock", "stok", "availability", "stokta"),
}
_VALUE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "black": ("black", "siyah"),
    "white": ("white", "beyaz"),
    "gray": ("gray", "grey", "gri"),
    "silver": ("silver", "gümüş", "gumus"),
    "blue": ("blue", "mavi"),
    "red": ("red", "kırmızı", "kirmizi"),
    "pink": ("pink", "pembe"),
    "wireless": ("wireless", "kablosuz", "bluetooth", "rf"),
    "bluetooth": ("bluetooth", "wireless", "kablosuz"),
    "wired": ("wired", "kablolu"),
    "mechanical": ("mechanical", "mekanik"),
    "matte": ("matte", "mat"),
    "dewy": ("dewy", "ıslak", "islak"),
    "satin": ("satin", "saten"),
    "full": ("full", "yüksek", "yuksek", "tam"),
    "medium": ("medium", "orta"),
    "light": ("light", "hafif", "sheer"),
    "oily": ("oily", "yağlı", "yagli"),
    "dry": ("dry", "kuru"),
    "combination": ("combination", "karma"),
    "sensitive": ("sensitive", "hassas"),
    "in stock": ("in stock", "stokta var", "available"),
}


@dataclass
class DiscoveredFilterOption:
    label: str
    value: str
    url: str | None = None
    param_name: str | None = None
    control_type: str = "link"  # link | checkbox | select | range


@dataclass
class DiscoveredFilterGroup:
    name: str
    canonical_key: str | None
    control_type: str  # link | checkbox | select | range
    param_name: str | None = None
    options: list[DiscoveredFilterOption] = field(default_factory=list)


@dataclass
class FilterApplicationResult:
    filtered_url: str | None
    applied_filters: list[str]
    unsupported_filters: list[str]
    discovered_groups: int


class _SearchFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.forms: list[dict] = []
        self._current: dict | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t == "form":
            self._current = {
                "action": attr_map.get("action", ""),
                "method": attr_map.get("method", "get").lower(),
                "role": attr_map.get("role", "").lower(),
                "inputs": [],
            }
        elif self._current is not None and t == "input":
            self._current["inputs"].append({
                "type": attr_map.get("type", "text").lower(),
                "name": attr_map.get("name", ""),
                "placeholder": attr_map.get("placeholder", ""),
            })

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "form" and self._current is not None:
            self.forms.append(self._current)
            self._current = None


def discover_search_endpoint(raw_html: str, base_url: str) -> str | None:
    """Dynamically locate a site's search URL template ({query}) from JSON-LD SearchAction or HTML <form>."""
    # 1. Schema.org WebSite.potentialAction SearchAction
    for obj in extract_jsonld_objects(raw_html):
        pot = obj.get("potentialAction")
        actions = pot if isinstance(pot, list) else ([pot] if isinstance(pot, dict) else [])
        for act in actions:
            if not isinstance(act, dict):
                continue
            atype = str(act.get("@type") or "")
            if "SearchAction" not in atype:
                continue
            target = act.get("target")
            url_tpl: str | None = None
            if isinstance(target, str):
                url_tpl = target
            elif isinstance(target, dict) and isinstance(target.get("urlTemplate"), str):
                url_tpl = target["urlTemplate"]
            if url_tpl and "{" in url_tpl and "}" in url_tpl:
                replaced = re.sub(r"\{[^}]+\}", "{query}", url_tpl)
                full = urljoin(base_url, replaced)
                if full.startswith(("http://", "https://")):
                    return full

    # 2. HTML <form> with a search input
    parser = _SearchFormParser()
    parser.feed(raw_html)
    best: tuple[int, str] | None = None
    for form in parser.forms:
        if form["method"] != "get":
            continue
        action = form["action"] or "/"
        # Normalize Amazon-style legacy /s/ref=... actions to clean /s
        if re.match(r"^/s/ref=", action, re.I):
            action = "/s"
        for inp in form["inputs"]:
            iname = inp["name"].strip()
            if not iname:
                continue
            itype = inp["type"]
            score = 0
            if itype == "search":
                score += 4
            if iname.casefold() in {"q", "query", "search", "arama"}:
                score += 4
            elif iname.casefold() == "k" and "/s" in action.casefold():
                score += 5
            elif iname.casefold() in _SEARCH_INPUT_NAMES:
                score += 3
            elif iname.casefold() == "field-keywords":
                score += 1
            if form["role"] == "search":
                score += 3
            if any(w in action.casefold() for w in ("search", "arama", "ara")) or action.rstrip("/") == "/s":
                score += 2
            if any(w in inp["placeholder"].casefold() for w in ("ara", "search", "ürün", "product")):
                score += 1
            if score >= 3:
                full_action = urljoin(base_url, action)
                parsed = urlparse(full_action)
                sep = "&" if parsed.query else "?"
                tpl = f"{full_action}{sep}{urlencode({iname: '__Q__'})}".replace("__Q__", "{query}")
                if best is None or score > best[0]:
                    best = (score, tpl)
    return best[1] if best else None


class _FacetParser(HTMLParser):
    def __init__(self, page_url: str) -> None:
        super().__init__()
        self.page_url = page_url
        self.groups: dict[str, DiscoveredFilterGroup] = {}
        self._heading_buf: list[str] = []
        self._in_heading = False
        self._current_heading = "Filters"
        self._in_anchor = False
        self._anchor_href: str | None = None
        self._anchor_buf: list[str] = []
        self._in_select: str | None = None
        self._in_option_val: str | None = None
        self._option_buf: list[str] = []
        self._in_refinements_depth = 0
        self._depth = 0

    def _canonical_group(self, heading: str) -> str | None:
        h = normalized(heading)
        for key, syns in _GROUP_SYNONYMS.items():
            if any(s in h for s in syns):
                return key
        return None

    def _add_option(self, group_name: str, control_type: str, opt: DiscoveredFilterOption, param_name: str | None = None) -> None:
        gname = group_name.strip()[:60] or "Filters"
        if gname not in self.groups:
            self.groups[gname] = DiscoveredFilterGroup(
                name=gname,
                canonical_key=self._canonical_group(gname) or (self._canonical_group(param_name or "")),
                control_type=control_type,
                param_name=param_name,
            )
        grp = self.groups[gname]
        if len(grp.options) < 40 and not any(o.label == opt.label and o.url == opt.url and o.value == opt.value for o in grp.options):
            grp.options.append(opt)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._depth += 1
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if attr_map.get("id", "").lower() in ("s-refinements", "filters", "facets") or "filter" in attr_map.get("class", "").lower():
            if self._in_refinements_depth == 0:
                self._in_refinements_depth = self._depth
        if t in ("h2", "h3", "h4", "legend", "span") and ("title" in attr_map.get("class", "").lower() or "bold" in attr_map.get("class", "").lower() or t in ("h2", "h3", "h4", "legend")):
            self._in_heading = True
            self._heading_buf = []
        if t == "a" and attr_map.get("href"):
            href = html_lib.unescape(attr_map["href"])
            if self._in_refinements_depth > 0 or _FACET_URL_RE.search(href):
                self._in_anchor = True
                self._anchor_href = urljoin(self.page_url, href)
                self._anchor_buf = []
        elif t == "input":
            itype = attr_map.get("type", "").lower()
            name = attr_map.get("name", "")
            val = attr_map.get("value", "")
            label = attr_map.get("aria-label") or attr_map.get("data-label") or val
            if itype in ("checkbox", "radio") and name and val:
                self._add_option(name, "checkbox", DiscoveredFilterOption(label=label.strip()[:60], value=val, param_name=name, control_type="checkbox"), param_name=name)
            elif itype in ("number", "range", "text") and name and any(w in name.casefold() for w in ("min", "max", "low-price", "high-price", "price", "fiyat")):
                self._add_option("Price", "range", DiscoveredFilterOption(label=name, value="", param_name=name, control_type="range"), param_name=name)
        elif t == "select" and attr_map.get("name"):
            self._in_select = attr_map["name"]
        elif t == "option" and self._in_select is not None:
            self._in_option_val = attr_map.get("value", "")
            self._option_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._in_heading and t in ("h2", "h3", "h4", "legend", "span"):
            txt = " ".join("".join(self._heading_buf).split())
            if 2 <= len(txt) <= 45:
                self._current_heading = txt
            self._in_heading = False
        if self._in_anchor and t == "a":
            label = " ".join("".join(self._anchor_buf).split())
            href = self._anchor_href or ""
            if label and len(label) <= 60 and href.startswith(("http://", "https://")) and _FACET_URL_RE.search(href):
                param_hint = ""
                for k, _ in parse_qsl(urlparse(href).query):
                    if any(s in k.casefold() for s in ("brand", "marka", "filter", "rh", "pref")):
                        param_hint = k
                        break
                self._add_option(
                    self._current_heading,
                    "link",
                    DiscoveredFilterOption(label=label, value=label, url=href, param_name=param_hint or None, control_type="link"),
                    param_name=param_hint or None,
                )
            self._in_anchor = False
            self._anchor_href = None
        if t == "option" and self._in_select is not None and self._in_option_val is not None:
            label = " ".join("".join(self._option_buf).split())
            if self._in_option_val and label:
                self._add_option(
                    self._in_select,
                    "select",
                    DiscoveredFilterOption(label=label[:60], value=self._in_option_val, param_name=self._in_select, control_type="select"),
                    param_name=self._in_select,
                )
            self._in_option_val = None
        if t == "select":
            self._in_select = None
        if self._in_refinements_depth and self._depth == self._in_refinements_depth:
            self._in_refinements_depth = 0
        self._depth = max(0, self._depth - 1)

    def handle_data(self, data: str) -> None:
        if self._in_heading:
            self._heading_buf.append(data)
        if self._in_anchor:
            self._anchor_buf.append(data)
        if self._in_option_val is not None:
            self._option_buf.append(data)


def discover_page_filters(raw_html: str, page_url: str) -> list[DiscoveredFilterGroup]:
    """Dynamically extract available filter controls (links, checkboxes, selects, ranges) from a results page."""
    parser = _FacetParser(page_url)
    parser.feed(raw_html)
    return list(parser.groups.values())


def _value_matches_label(want_value: str, option_label: str) -> bool:
    want = normalized(want_value).strip()
    opt = normalized(option_label).strip()
    if not want or not opt:
        return False
    if want == opt or want in opt:
        return True
    for key, syns in _VALUE_SYNONYMS.items():
        if want == key or want in syns:
            if any(re.search(rf"\b{re.escape(s)}\b", opt) for s in syns):
                return True
    return False


def _merge_query_params(base_url: str, extra_url_or_params: str | dict[str, str]) -> str:
    parsed = urlparse(base_url)
    params = dict(parse_qsl(parsed.query, keep_blank_values=False))
    if isinstance(extra_url_or_params, str):
        other = urlparse(extra_url_or_params)
        for k, v in parse_qsl(other.query, keep_blank_values=False):
            if k == "rh" and "rh" in params:
                existing_parts = [p for p in params["rh"].split(",") if p]
                for part in v.split(","):
                    if part and part not in existing_parts:
                        existing_parts.append(part)
                params["rh"] = ",".join(existing_parts)
            else:
                params[k] = v
        # Keep the target path when base_url is unchanged.
        return urlunparse(parsed._replace(query=urlencode(params)))
    params.update(extra_url_or_params)
    return urlunparse(parsed._replace(query=urlencode(params)))


def apply_discovered_filters(
    filters: dict,
    groups: list[DiscoveredFilterGroup],
    current_url: str,
    *,
    allow_url: Callable[[str], bool] | None = None,
    strip_disallowed_params: tuple[str, ...] = (),
) -> FilterApplicationResult:
    """Match explicitly requested filter criteria to discovered page controls without fabricating unavailable filters."""
    applied: list[str] = []
    unsupported: list[str] = []
    next_url = current_url
    changed = False

    def sanitize(url: str) -> str:
        if not strip_disallowed_params:
            return url
        p = urlparse(url)
        kept = [(k, v) for k, v in parse_qsl(p.query) if k not in strip_disallowed_params]
        return urlunparse(p._replace(query=urlencode(kept)))

    def try_apply(candidate_url: str, label: str) -> bool:
        nonlocal next_url, changed
        clean = sanitize(candidate_url)
        if allow_url is not None and not allow_url(clean):
            return False
        next_url = clean
        changed = True
        applied.append(label)
        return True

    # 1. Price ceiling / floor via discovered range inputs
    budget_max = filters.get("budget_try")
    budget_min = filters.get("min_budget_try")
    if budget_max is not None or budget_min is not None:
        range_params: dict[str, str] = {}
        for grp in groups:
            if grp.control_type != "range":
                continue
            for opt in grp.options:
                pname = (opt.param_name or "").casefold()
                if budget_min is not None and any(w in pname for w in ("min", "low-price")):
                    range_params[opt.param_name or ""] = str(int(budget_min))
                if budget_max is not None and any(w in pname for w in ("max", "high-price")):
                    range_params[opt.param_name or ""] = str(int(budget_max))
        if range_params:
            cand_url = _merge_query_params(next_url, range_params)
            if try_apply(cand_url, f"price:{budget_min or 0}-{budget_max or ''}"):
                pass
            else:
                unsupported.append("price_range (disallowed by robots.txt)")
        else:
            unsupported.append("price_range")

    # 2. Structured user requirements (brand, color, connectivity, switch_type, finish, coverage, skin_type, etc.)
    for req in filters.get("requirements") or []:
        if not isinstance(req, dict):
            continue
        req_name = str(req.get("name") or "").strip()
        req_val = str(req.get("value") or "").strip()
        if not req_name or not req_val:
            continue
        req_label = f"{req_name}={req_val}"
        req_norm = normalized(req_name)
        matched = False
        for grp in groups:
            for opt in grp.options:
                if opt.control_type == "range":
                    continue
                if _value_matches_label(req_val, opt.label):
                    if opt.url:
                        cand_url = _merge_query_params(next_url, opt.url) if opt.param_name == "rh" else opt.url
                        if try_apply(cand_url, req_label):
                            matched = True
                            break
                    elif opt.param_name and opt.value:
                        # Prefer group matching when param_name is ambiguous
                        if grp.canonical_key and grp.canonical_key in req_norm or opt.control_type in ("checkbox", "select"):
                            cand_url = _merge_query_params(next_url, {opt.param_name: opt.value})
                            if try_apply(cand_url, req_label):
                                matched = True
                                break
            if matched:
                break
        if not matched:
            unsupported.append(req_label)

    return FilterApplicationResult(
        filtered_url=next_url if changed else None,
        applied_filters=applied,
        unsupported_filters=unsupported,
        discovered_groups=len(groups),
    )
