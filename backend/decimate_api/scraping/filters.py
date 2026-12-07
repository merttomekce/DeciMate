"""Dynamic search form discovery, runtime HTML/JSON filter parsing, and filter-to-brief mapping.

Guarantees:
* Zero hardcoded per-site filter schemas or closed product-category filter tables.
* Inspects live search results HTML (checkboxes, radios, dropdowns, range/price inputs, facet links,
  and JSON facet payloads) to discover what controls a website actually supports.
* Never fabricates or guesses filter query parameters when a requested feature has no site control;
  unsupported features are reported explicitly for downstream product evaluation.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Literal
from urllib.parse import parse_qsl, quote_plus, urlencode, urljoin, urlsplit, urlunsplit

from pydantic import BaseModel, Field

from ..budget_intent import normalized
from ..research_models import Brief

FilterControlType = Literal["checkbox", "dropdown", "slider", "price_range", "link_facet"]


class DiscoveredFilterOption(BaseModel):
    option_id: str
    label: str
    value: str
    param_name: str | None = None
    href: str | None = None
    checked: bool = False


class DiscoveredFilterGroup(BaseModel):
    group_id: str
    name: str
    control_type: FilterControlType
    param_name: str | None = None
    min_param: str | None = None
    max_param: str | None = None
    min_bound: float | None = None
    max_bound: float | None = None
    form_action: str | None = None
    form_hidden: dict[str, str] = Field(default_factory=dict)
    options: list[DiscoveredFilterOption] = Field(default_factory=list)


class AppliedSiteFilter(BaseModel):
    requirement: str
    filter_group: str
    control_type: FilterControlType
    applied_label: str
    query_param: str
    applied_value: str


class FilterApplicationPlan(BaseModel):
    filtered_url: str | None = None
    applied_filters: list[AppliedSiteFilter] = Field(default_factory=list)
    unsupported_requirements: list[str] = Field(default_factory=list)
    discovered_groups_count: int = 0


_SEARCH_NAME_HINTS = {
    "q",
    "query",
    "search",
    "s",
    "k",
    "keyword",
    "keywords",
    "term",
    "arama",
    "kelime",
    "ara",
    "search_query",
    "searchkey",
    "field-keywords",
}
_SEARCH_TEXT_RE = re.compile(r"\b(?:search|ara|arama|product|ürün|urun|keyword)\b", re.I)
_SORT_PARAM_RE = re.compile(r"\b(?:sort|order|siralama|sıralama|limit|per_page|page|sayfa|view)\b", re.I)
_FILTER_CONTAINER_RE = re.compile(r"(?:filter|facet|sidebar|refine|filtre|ozellik|feature|accordion)", re.I)
_PRICE_TEXT_RE = re.compile(r"\b(?:price|fiyat|tutar|budget|bütçe|butce|tl|try)\b|₺", re.I)
_MIN_NAME_RE = re.compile(r"(?:^|[_-])(?:min|low|from|start|p1|fiyat_?min|min_?price|min_?fiyat|en_?az)(?:$|[_-])", re.I)
_MAX_NAME_RE = re.compile(r"(?:^|[_-])(?:max|high|to|end|p2|fiyat_?max|max_?price|max_?fiyat|en_?cok)(?:$|[_-])", re.I)

_SYNONYMS: dict[str, tuple[str, ...]] = {
    "wireless": ("wireless", "kablosuz", "2.4 ghz", "2.4ghz", "rf", "bluetooth"),
    "kablosuz": ("wireless", "kablosuz", "2.4 ghz", "2.4ghz", "rf", "bluetooth"),
    "wired": ("wired", "kablolu", "usb"),
    "kablolu": ("wired", "kablolu", "usb"),
    "bluetooth": ("bluetooth", "bt", "kablosuz", "wireless"),
    "connectivity": ("connectivity", "connection", "connection type", "baglanti", "bağlantı", "bağlantı tipi", "interface"),
    "bağlantı": ("connectivity", "connection", "baglanti", "bağlantı"),
    "color": ("color", "colour", "renk"),
    "renk": ("color", "colour", "renk"),
    "black": ("black", "siyah"),
    "siyah": ("black", "siyah"),
    "white": ("white", "beyaz"),
    "beyaz": ("white", "beyaz"),
    "gray": ("gray", "grey", "gri"),
    "grey": ("gray", "grey", "gri"),
    "gri": ("gray", "grey", "gri"),
    "silver": ("silver", "gümüş", "gumus"),
    "red": ("red", "kırmızı", "kirmizi"),
    "kırmızı": ("red", "kırmızı", "kirmizi"),
    "blue": ("blue", "mavi"),
    "mavi": ("blue", "mavi"),
    "brown": ("brown", "kahverengi"),
    "kahverengi": ("brown", "kahverengi"),
    "switch": ("switch", "switches", "anahtar", "switch tipi", "switch type"),
    "switch type": ("switch", "switches", "anahtar", "switch tipi", "switch type"),
    "hot-swappable": ("hot-swappable", "hot swappable", "hotswap", "hot swap"),
    "hot swappable": ("hot-swappable", "hot swappable", "hotswap", "hot swap"),
    "yes": ("yes", "var", "evet", "true", "destekliyor", "mevcut"),
    "brand": ("brand", "marka"),
    "marka": ("brand", "marka"),
    "ram": ("ram", "bellek", "memory"),
    "storage": ("storage", "ssd", "depolama", "kapasite"),
    "resolution": ("resolution", "çözünürlük", "cozunurluk"),
    "refresh rate": ("refresh rate", "yenileme hızı", "yenileme hizi", "hz"),
    "panel technology": ("panel", "panel tipi", "ekran teknolojisi", "panel type"),
    "noise cancellation": ("anc", "noise cancellation", "noise cancelling", "gürültü engelleme", "gurultu engelleme"),
}


def _norm_tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9çğıöşü]+", normalized(text)))


def _expand_terms(text: str) -> set[str]:
    norm = " ".join(normalized(text).split())
    out = _norm_tokens(norm)
    if norm:
        out.add(norm)
    for token in list(out):
        for syn in _SYNONYMS.get(token, ()):
            out.add(syn)
            out.update(_norm_tokens(syn))
    for k, syns in _SYNONYMS.items():
        if k in norm:
            for syn in syns:
                out.add(syn)
                out.update(_norm_tokens(syn))
    return out


def _clean_text(raw: str) -> str:
    return re.sub(r"\s+", " ", raw).strip()


def _to_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    cleaned = re.sub(r"[^\d.,-]", "", raw).replace(",", ".")
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


# --------------------------------------------------------------------------- Search Form Discovery


@dataclass
class _FormRecord:
    action: str = ""
    method: str = "get"
    role: str = ""
    inputs: list[dict[str, str]] = field(default_factory=list)


class _SearchFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[_FormRecord] = []
        self._cur: _FormRecord | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t == "form":
            self._cur = _FormRecord(
                action=attr_map.get("action", ""),
                method=(attr_map.get("method") or "get").lower(),
                role=attr_map.get("role", "").lower(),
            )
        elif t == "input" and self._cur is not None:
            self._cur.inputs.append(attr_map)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "form" and self._cur is not None:
            self.forms.append(self._cur)
            self._cur = None


def discover_search_form(raw_html: str, page_url: str) -> tuple[str, str, dict[str, str]] | None:
    """Inspect HTML `<form>` elements and return `(action_url, query_param, hidden_inputs)` if a search form exists."""
    parser = _SearchFormParser()
    parser.feed(raw_html)
    parser.close()

    best_score = 0
    best: tuple[str, str, dict[str, str]] | None = None
    for form in parser.forms:
        if form.method not in ("", "get"):
            continue
        input_types = {(inp.get("type") or "text").lower() for inp in form.inputs}
        if "password" in input_types or "email" in input_types:
            continue
        hidden: dict[str, str] = {}
        candidates: list[tuple[int, str]] = []
        for inp in form.inputs:
            itype = (inp.get("type") or "text").lower()
            name = (inp.get("name") or "").strip()
            if itype == "hidden" and name:
                hidden[name] = inp.get("value", "")
                continue
            if itype not in ("search", "text", "") or not name:
                continue
            score = 0
            if itype == "search":
                score += 5
            if form.role == "search":
                score += 4
            n_fold = name.lower()
            if n_fold in _SEARCH_NAME_HINTS:
                score += 4
            elif any(h in n_fold for h in ("search", "query", "ara", "kelime")):
                score += 2
            meta_txt = " ".join((inp.get("placeholder", ""), inp.get("aria-label", ""), inp.get("id", "")))
            if _SEARCH_TEXT_RE.search(meta_txt):
                score += 2
            if score > 0:
                candidates.append((score, name))
        if not candidates:
            continue
        candidates.sort(key=lambda pair: pair[0], reverse=True)
        top_score, param = candidates[0]
        if top_score > best_score:
            action = urljoin(page_url, form.action or page_url)
            best_score = top_score
            best = (action, param, hidden)
    return best


def build_search_url_from_discovery(
    base_url: str,
    raw_home_html: str | None,
    query: str,
    configured_template: str | None = None,
) -> str:
    """Resolve website search URL from configured template, discovered HTML `<form>`, or conventional `/search?q=`."""
    clean_base = base_url.rstrip("/")
    tmpl = (configured_template or "").strip()
    if tmpl and "{query}" in tmpl:
        path = tmpl.replace("{query}", quote_plus(query))
        return path if path.startswith("http") else urljoin(clean_base + "/", path.lstrip("/"))

    if raw_home_html:
        form = discover_search_form(raw_home_html, base_url)
        if form is not None:
            action, param, hidden = form
            parts = urlsplit(action)
            q_pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != param]
            for hk, hv in hidden.items():
                if hk != param:
                    q_pairs.append((hk, hv))
            q_pairs.append((param, query))
            return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(q_pairs), ""))

    return f"{clean_base}/search?q={quote_plus(query)}"


# --------------------------------------------------------------------------- Dynamic Filter Discovery


class _FilterDomParser(HTMLParser):
    def __init__(self, page_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.page_url = page_url
        self.groups: list[DiscoveredFilterGroup] = []
        self._stack: list[tuple[str, dict[str, str]]] = []
        self._labels_by_for: dict[str, str] = {}
        self._cur_label_for: str | None = None
        self._cur_label_chunks: list[str] = []
        self._inline_label_active = False
        self._inline_label_chunks: list[str] = []
        self._last_inline_input_ref: DiscoveredFilterOption | None = None

        self._cur_fieldset_legend = ""
        self._in_legend = False
        self._legend_chunks: list[str] = []

        self._cur_heading_text = ""
        self._in_heading = False
        self._heading_chunks: list[str] = []

        self._cur_form_action: str | None = None
        self._cur_form_hidden: dict[str, str] = {}

        self._in_select: dict[str, Any] | None = None
        self._in_option: dict[str, Any] | None = None
        self._option_chunks: list[str] = []

        self._in_link: dict[str, Any] | None = None
        self._link_chunks: list[str] = []

        self._in_script = False
        self._script_chunks: list[str] = []
        self.script_texts: list[str] = []

        self._checkbox_buckets: dict[str, DiscoveredFilterGroup] = {}
        self._range_inputs: list[tuple[str, dict[str, str], str, str | None, dict[str, str]]] = []

    def _inside_filter_container(self) -> tuple[bool, str]:
        hint_name = ""
        is_filter = False
        for tag, attrs in reversed(self._stack):
            cls_id = f"{attrs.get('class', '')} {attrs.get('id', '')} {attrs.get('aria-label', '')}"
            if tag == "aside" or _FILTER_CONTAINER_RE.search(cls_id) or "data-filter" in attrs or "data-facet" in attrs:
                is_filter = True
                if not hint_name:
                    hint_name = attrs.get("data-filter-name") or attrs.get("aria-label") or ""
        return is_filter, hint_name

    def _context_group_name(self, attrs: dict[str, str], fallback: str) -> str:
        if self._cur_fieldset_legend:
            return self._cur_fieldset_legend
        for _, st_attrs in reversed(self._stack):
            lbl = st_attrs.get("data-filter-group") or st_attrs.get("data-filter") or st_attrs.get("aria-label")
            if lbl and len(_clean_text(lbl)) >= 2:
                return _clean_text(lbl)
        if self._cur_heading_text:
            return self._cur_heading_text
        return _clean_text(attrs.get("aria-label") or fallback) or fallback

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        self._stack.append((t, attr_map))

        if t == "script":
            self._in_script = True
            self._script_chunks = []
            return
        if t == "form":
            self._cur_form_action = urljoin(self.page_url, attr_map.get("action") or self.page_url)
            self._cur_form_hidden = {}
            self._cur_heading_text = ""
        elif t == "fieldset":
            self._cur_fieldset_legend = ""
        elif t == "legend":
            self._in_legend = True
            self._legend_chunks = []
        elif t in ("h2", "h3", "h4", "h5", "summary") or any(
            k in (attr_map.get("class") or "").lower() for k in ("filter-title", "facet-title", "filter-heading")
        ):
            self._in_heading = True
            self._heading_chunks = []
        elif t == "label":
            f_attr = attr_map.get("for", "").strip()
            if f_attr:
                self._cur_label_for = f_attr
                self._cur_label_chunks = []
            else:
                self._inline_label_active = True
                self._inline_label_chunks = []
                self._last_inline_input_ref = None
        elif t == "input":
            itype = (attr_map.get("type") or "text").lower()
            name = (attr_map.get("name") or "").strip()
            value = (attr_map.get("value") or "").strip()
            if itype == "hidden" and name and self._cur_form_action is not None:
                self._cur_form_hidden[name] = value
            elif itype in ("checkbox", "radio") and name:
                group_name = self._context_group_name(attr_map, name.replace("_", " ").title())
                b_key = f"{name}::{group_name.casefold()}"
                grp = self._checkbox_buckets.get(b_key)
                if grp is None:
                    grp = DiscoveredFilterGroup(
                        group_id=f"cb_{len(self._checkbox_buckets) + 1}",
                        name=group_name,
                        control_type="checkbox",
                        param_name=name,
                        form_action=self._cur_form_action,
                        form_hidden=dict(self._cur_form_hidden),
                    )
                    self._checkbox_buckets[b_key] = grp
                opt_label = _clean_text(attr_map.get("aria-label") or attr_map.get("data-label") or value)
                opt = DiscoveredFilterOption(
                    option_id=attr_map.get("id") or f"{name}_{len(grp.options) + 1}",
                    label=opt_label or value,
                    value=value or opt_label,
                    param_name=name,
                    checked="checked" in attr_map,
                )
                grp.options.append(opt)
                if self._inline_label_active:
                    self._last_inline_input_ref = opt
            elif itype in ("range", "number", "text") and name and name.lower() not in _SEARCH_NAME_HINTS:
                in_filter, _ = self._inside_filter_container()
                hint_str = " ".join(
                    (name, attr_map.get("id", ""), attr_map.get("placeholder", ""), attr_map.get("aria-label", ""))
                )
                if (
                    itype == "range"
                    or _MIN_NAME_RE.search(name)
                    or _MAX_NAME_RE.search(name)
                    or (in_filter and (_PRICE_TEXT_RE.search(hint_str) or _PRICE_TEXT_RE.search(self._cur_heading_text)))
                ):
                    g_name = self._context_group_name(attr_map, "Price range" if _PRICE_TEXT_RE.search(hint_str) else name)
                    self._range_inputs.append(
                        (itype, attr_map, g_name, self._cur_form_action, dict(self._cur_form_hidden))
                    )
        elif t == "select":
            name = (attr_map.get("name") or "").strip()
            if name and not _SORT_PARAM_RE.search(name):
                g_name = self._context_group_name(attr_map, name.replace("_", " ").title())
                self._in_select = {
                    "name": name,
                    "group_name": g_name,
                    "form_action": self._cur_form_action,
                    "form_hidden": dict(self._cur_form_hidden),
                    "options": [],
                }
        elif t == "option" and self._in_select is not None:
            self._in_option = {"value": attr_map.get("value"), "selected": "selected" in attr_map}
            self._option_chunks = []
        elif t == "a" and attr_map.get("href"):
            in_filter, _ = self._inside_filter_container()
            if in_filter:
                g_name = self._context_group_name(attr_map, "Filter")
                self._in_link = {"href": urljoin(self.page_url, attr_map["href"]), "group_name": g_name}
                self._link_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._script_chunks.append(data)
            return
        if self._in_legend:
            self._legend_chunks.append(data)
        if self._in_heading:
            self._heading_chunks.append(data)
        if self._cur_label_for is not None:
            self._cur_label_chunks.append(data)
        if self._inline_label_active:
            self._inline_label_chunks.append(data)
        if self._in_option is not None:
            self._option_chunks.append(data)
        if self._in_link is not None:
            self._link_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "script" and self._in_script:
            self._in_script = False
            self.script_texts.append("".join(self._script_chunks))
        elif t == "legend" and self._in_legend:
            self._in_legend = False
            self._cur_fieldset_legend = _clean_text("".join(self._legend_chunks))
        elif self._in_heading and t in ("h2", "h3", "h4", "h5", "summary", "div", "span"):
            self._in_heading = False
            txt = _clean_text("".join(self._heading_chunks))
            if txt:
                self._cur_heading_text = txt
        elif t == "label":
            if self._cur_label_for is not None:
                lbl_txt = _clean_text("".join(self._cur_label_chunks))
                if lbl_txt:
                    self._labels_by_for[self._cur_label_for] = lbl_txt
                self._cur_label_for = None
            elif self._inline_label_active:
                lbl_txt = _clean_text("".join(self._inline_label_chunks))
                if lbl_txt and self._last_inline_input_ref is not None:
                    self._last_inline_input_ref.label = lbl_txt
                self._inline_label_active = False
                self._last_inline_input_ref = None
        elif t == "option" and self._in_option is not None and self._in_select is not None:
            lbl = _clean_text("".join(self._option_chunks))
            val = self._in_option["value"]
            if val is None:
                val = lbl
            if str(val).strip():
                self._in_select["options"].append(
                    DiscoveredFilterOption(
                        option_id=f"{self._in_select['name']}_{len(self._in_select['options']) + 1}",
                        label=lbl or str(val),
                        value=str(val),
                        param_name=self._in_select["name"],
                        checked=bool(self._in_option["selected"]),
                    )
                )
            self._in_option = None
        elif t == "select" and self._in_select is not None:
            if self._in_select["options"]:
                self.groups.append(
                    DiscoveredFilterGroup(
                        group_id=f"dd_{len(self.groups) + 1}",
                        name=self._in_select["group_name"],
                        control_type="dropdown",
                        param_name=self._in_select["name"],
                        form_action=self._in_select["form_action"],
                        form_hidden=self._in_select["form_hidden"],
                        options=self._in_select["options"],
                    )
                )
            self._in_select = None
        elif t == "a" and self._in_link is not None:
            lbl = _clean_text("".join(self._link_chunks))
            href = self._in_link["href"]
            g_name = self._in_link["group_name"]
            self._in_link = None
            if lbl and href and href != self.page_url:
                p_parts = urlsplit(self.page_url)
                h_parts = urlsplit(href)
                base_q = dict(parse_qsl(p_parts.query))
                link_q = dict(parse_qsl(h_parts.query))
                diff_params = [(k, v) for k, v in link_q.items() if base_q.get(k) != v and not _SORT_PARAM_RE.search(k)]
                if diff_params or h_parts.path != p_parts.path:
                    p_name, p_val = diff_params[0] if diff_params else (None, lbl)
                    key = f"link::{g_name.casefold()}"
                    grp = self._checkbox_buckets.get(key)
                    if grp is None:
                        grp = DiscoveredFilterGroup(
                            group_id=f"lf_{len(self._checkbox_buckets) + 1}",
                            name=g_name,
                            control_type="link_facet",
                            param_name=p_name,
                        )
                        self._checkbox_buckets[key] = grp
                    grp.options.append(
                        DiscoveredFilterOption(
                            option_id=f"opt_{len(grp.options) + 1}",
                            label=lbl,
                            value=p_val,
                            param_name=p_name,
                            href=href,
                        )
                    )
        elif t == "fieldset":
            self._cur_fieldset_legend = ""
        elif t == "form":
            self._cur_form_action = None
            self._cur_form_hidden = {}

        if self._stack:
            for idx in range(len(self._stack) - 1, -1, -1):
                if self._stack[idx][0] == t:
                    del self._stack[idx:]
                    break

    def finalize(self) -> list[DiscoveredFilterGroup]:
        # Resolve explicit `<label for="...">` texts on checkboxes/radios
        for grp in self._checkbox_buckets.values():
            for opt in grp.options:
                if opt.option_id in self._labels_by_for:
                    opt.label = self._labels_by_for[opt.option_id]
            if grp.options:
                self.groups.append(grp)

        # Pair range / min-max price inputs dynamically
        range_by_group: dict[str, dict[str, Any]] = {}
        for itype, attrs, g_name, form_action, form_hidden in self._range_inputs:
            name = attrs.get("name", "")
            g_key = g_name.casefold()
            bucket = range_by_group.setdefault(
                g_key,
                {
                    "name": g_name,
                    "sliders": [],
                    "min_param": None,
                    "max_param": None,
                    "min_bound": None,
                    "max_bound": None,
                    "form_action": form_action,
                    "form_hidden": form_hidden,
                },
            )
            b_min = _to_float(attrs.get("min"))
            b_max = _to_float(attrs.get("max"))
            if b_min is not None:
                bucket["min_bound"] = b_min
            if b_max is not None:
                bucket["max_bound"] = b_max

            hint = f"{name} {attrs.get('id', '')} {attrs.get('placeholder', '')} {attrs.get('aria-label', '')}"
            if itype == "range" and not _MIN_NAME_RE.search(hint) and not _MAX_NAME_RE.search(hint):
                bucket["sliders"].append((name, g_name, b_min, b_max, form_action, form_hidden))
            elif _MIN_NAME_RE.search(hint) and bucket["min_param"] is None:
                bucket["min_param"] = name
            elif _MAX_NAME_RE.search(hint) and bucket["max_param"] is None:
                bucket["max_param"] = name
            elif bucket["min_param"] is None:
                bucket["min_param"] = name
            elif bucket["max_param"] is None:
                bucket["max_param"] = name

        for b in range_by_group.values():
            for s_name, s_label, s_min, s_max, s_action, s_hidden in b["sliders"]:
                self.groups.append(
                    DiscoveredFilterGroup(
                        group_id=f"sl_{len(self.groups) + 1}",
                        name=s_label,
                        control_type="slider",
                        max_param=s_name,
                        param_name=s_name,
                        min_bound=s_min,
                        max_bound=s_max,
                        form_action=s_action,
                        form_hidden=s_hidden,
                    )
                )
            if b["min_param"] or b["max_param"]:
                ctrl: FilterControlType = (
                    "price_range"
                    if _PRICE_TEXT_RE.search(f"{b['name']} {b['min_param'] or ''} {b['max_param'] or ''}")
                    else "slider"
                )
                self.groups.append(
                    DiscoveredFilterGroup(
                        group_id=f"pr_{len(self.groups) + 1}",
                        name=b["name"],
                        control_type=ctrl,
                        min_param=b["min_param"],
                        max_param=b["max_param"],
                        min_bound=b["min_bound"],
                        max_bound=b["max_bound"],
                        form_action=b["form_action"],
                        form_hidden=b["form_hidden"],
                    )
                )

        # Also inspect embedded JSON facet payloads if present in <script> blocks
        existing_names = {g.name.casefold() for g in self.groups}
        for script_txt in self.script_texts:
            stripped = script_txt.strip()
            if not stripped.startswith("{") or ("facets" not in stripped and "filters" not in stripped):
                continue
            try:
                data = json.loads(stripped)
            except ValueError:
                continue
            self._collect_json_facets(data, existing_names)

        return self.groups

    def _collect_json_facets(self, node: Any, existing_names: set[str], depth: int = 0) -> None:
        if depth > 7:
            return
        if isinstance(node, dict):
            for k in ("facets", "filters", "aggregations"):
                val = node.get(k)
                if isinstance(val, list):
                    for entry in val:
                        if not isinstance(entry, dict):
                            continue
                        g_name = _clean_text(str(entry.get("name") or entry.get("label") or entry.get("title") or ""))
                        p_name = entry.get("param") or entry.get("key") or entry.get("field")
                        raw_opts = entry.get("options") or entry.get("values") or entry.get("buckets")
                        if not g_name or not isinstance(raw_opts, list) or g_name.casefold() in existing_names:
                            continue
                        opts: list[DiscoveredFilterOption] = []
                        for idx, ro in enumerate(raw_opts):
                            if not isinstance(ro, dict):
                                continue
                            o_lbl = _clean_text(str(ro.get("label") or ro.get("name") or ro.get("value") or ""))
                            o_val = str(ro.get("value") or ro.get("id") or o_lbl)
                            if o_lbl and o_val:
                                opts.append(
                                    DiscoveredFilterOption(
                                        option_id=f"jf_{idx}",
                                        label=o_lbl,
                                        value=o_val,
                                        param_name=str(p_name) if p_name else None,
                                        href=urljoin(self.page_url, str(ro["url"])) if ro.get("url") else None,
                                    )
                                )
                        if opts:
                            existing_names.add(g_name.casefold())
                            self.groups.append(
                                DiscoveredFilterGroup(
                                    group_id=f"jf_{len(self.groups) + 1}",
                                    name=g_name,
                                    control_type="checkbox" if p_name else "link_facet",
                                    param_name=str(p_name) if p_name else None,
                                    options=opts,
                                )
                            )
            for v in node.values():
                if isinstance(v, (dict, list)):
                    self._collect_json_facets(v, existing_names, depth + 1)
        elif isinstance(node, list):
            for item in node[:40]:
                if isinstance(item, (dict, list)):
                    self._collect_json_facets(item, existing_names, depth + 1)


def discover_page_filters(raw_html: str, page_url: str) -> list[DiscoveredFilterGroup]:
    """Dynamically discover checkboxes, dropdowns, sliders, price ranges, and facet links on a search results page."""
    parser = _FilterDomParser(page_url)
    parser.feed(raw_html)
    parser.close()
    return parser.finalize()


# --------------------------------------------------------------------------- Dynamic Brief -> Filter Mapping


def _score_option_match(
    req_name: str,
    req_value: str,
    group: DiscoveredFilterGroup,
    opt: DiscoveredFilterOption,
) -> int:
    val_norm = " ".join(normalized(req_value).split())
    opt_norm = " ".join(normalized(opt.label).split())
    opt_val_norm = " ".join(normalized(opt.value).split())
    if not val_norm or (not opt_norm and not opt_val_norm):
        return 0

    req_val_terms = _expand_terms(req_value)
    req_name_terms = _expand_terms(req_name)
    grp_terms = _expand_terms(group.name)
    opt_terms = _expand_terms(opt.label) | _expand_terms(opt.value)

    score = 0
    if val_norm == opt_norm or val_norm == opt_val_norm:
        score += 10
    elif val_norm in ("yes", "true", "var", "evet"):
        # Boolean feature requested (e.g. "Hot-swappable: Yes" or "ANC: Yes") -> match option whose label expresses that feature
        name_overlap = req_name_terms & opt_terms
        if name_overlap:
            score += 6
        elif req_name_terms & grp_terms and opt_norm in ("yes", "true", "var", "evet"):
            score += 6
        else:
            return 0
    else:
        val_overlap = req_val_terms & opt_terms
        if not val_overlap:
            return 0
        score += 4 * len(val_overlap)

    if req_name_terms & grp_terms:
        score += 3
    return score


def _apply_query_updates(base_url: str, updates: list[tuple[str, str]]) -> str:
    parts = urlsplit(base_url)
    existing = parse_qsl(parts.query, keep_blank_values=True)
    # Replace scalar single-value params (price min/max), allow additive repeated params if checkbox options differ
    scalar_keys = {k for k, _ in updates}
    cleaned = [(k, v) for k, v in existing if k not in scalar_keys]
    cleaned.extend(updates)
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(cleaned), ""))


def match_and_apply_filters(
    brief: Brief,
    groups: list[DiscoveredFilterGroup],
    search_results_url: str,
) -> FilterApplicationPlan:
    """Map requested budget & features strictly onto discovered filter controls without inventing parameters."""
    applied: list[AppliedSiteFilter] = []
    unsupported: list[str] = []
    query_updates: list[tuple[str, str]] = []
    chosen_base_url = search_results_url

    # 1. Price / Budget filter mapping
    if brief.min_budget_try is not None or brief.budget_try is not None:
        price_groups = [g for g in groups if g.control_type in ("price_range", "slider") and _PRICE_TEXT_RE.search(f"{g.name} {g.min_param or ''} {g.max_param or ''}")]
        if not price_groups:
            price_groups = [g for g in groups if g.control_type == "price_range"]

        price_applied = False
        if price_groups:
            pg = price_groups[0]
            if pg.form_action and pg.form_action.startswith("http"):
                pass
            if brief.min_budget_try is not None and pg.min_param:
                min_v = brief.min_budget_try
                if pg.min_bound is not None:
                    min_v = max(int(pg.min_bound), min_v)
                query_updates.append((pg.min_param, str(min_v)))
                applied.append(
                    AppliedSiteFilter(
                        requirement=f"Min budget: {brief.min_budget_try} TL",
                        filter_group=pg.name,
                        control_type=pg.control_type,
                        applied_label=f">= {min_v}",
                        query_param=pg.min_param,
                        applied_value=str(min_v),
                    )
                )
                price_applied = True
            if brief.budget_try is not None and pg.max_param:
                max_v = brief.budget_try
                if pg.max_bound is not None:
                    max_v = min(int(pg.max_bound), max_v)
                query_updates.append((pg.max_param, str(max_v)))
                applied.append(
                    AppliedSiteFilter(
                        requirement=f"Max budget: {brief.budget_try} TL",
                        filter_group=pg.name,
                        control_type=pg.control_type,
                        applied_label=f"<= {max_v}",
                        query_param=pg.max_param,
                        applied_value=str(max_v),
                    )
                )
                price_applied = True

        if not price_applied:
            label = (
                f"Budget ({brief.min_budget_try or 0}–{brief.budget_try or '∞'} TL)"
                if brief.min_budget_try
                else f"Budget (max {brief.budget_try} TL)"
            )
            unsupported.append(label)

    # 2. Requirement & feature filter mapping
    feature_targets: list[tuple[str, str, str]] = [
        (r.name, r.value, f"{r.name}: {r.value}") for r in brief.requirements
    ]
    for pref in brief.preferences:
        low = normalized(pref)
        if _PRICE_TEXT_RE.search(low):
            continue
        if any(normalized(pref) in normalized(r.value) for r in brief.requirements):
            continue
        feature_targets.append((pref, pref, pref))

    for req_name, req_value, display_req in feature_targets:
        best_score = 0
        best_pair: tuple[DiscoveredFilterGroup, DiscoveredFilterOption] | None = None
        for grp in groups:
            if grp.control_type not in ("checkbox", "dropdown", "link_facet"):
                continue
            for opt in grp.options:
                sc = _score_option_match(req_name, req_value, grp, opt)
                if sc > best_score:
                    best_score = sc
                    best_pair = (grp, opt)

        if best_pair is not None and best_score >= 4:
            grp, opt = best_pair
            if opt.param_name:
                query_updates.append((opt.param_name, opt.value))
                applied.append(
                    AppliedSiteFilter(
                        requirement=display_req,
                        filter_group=grp.name,
                        control_type=grp.control_type,
                        applied_label=opt.label,
                        query_param=opt.param_name,
                        applied_value=opt.value,
                    )
                )
            elif opt.href:
                chosen_base_url = opt.href
                applied.append(
                    AppliedSiteFilter(
                        requirement=display_req,
                        filter_group=grp.name,
                        control_type=grp.control_type,
                        applied_label=opt.label,
                        query_param="href",
                        applied_value=opt.href,
                    )
                )
            else:
                unsupported.append(display_req)
        else:
            unsupported.append(display_req)

    filtered_url: str | None = None
    if applied:
        filtered_url = _apply_query_updates(chosen_base_url, query_updates) if query_updates else chosen_base_url

    return FilterApplicationPlan(
        filtered_url=filtered_url,
        applied_filters=applied,
        unsupported_requirements=list(dict.fromkeys(unsupported)),
        discovered_groups_count=len(groups),
    )
