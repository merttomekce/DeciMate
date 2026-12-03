"""robots.txt policy with Google-style wildcard matching.

``urllib.robotparser`` ignores ``*`` and ``$`` inside paths, which Akakçe, Cimri and most
large sites rely on, so this module implements the matching rules itself:

* the group with the most specific matching ``User-agent`` token wins, else ``*``;
* rule patterns support ``*`` and a trailing ``$``;
* the longest matching pattern decides; on a tie ``Allow`` wins;
* an empty ``Disallow`` allows everything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse


@dataclass
class Rule:
    allow: bool
    pattern: str
    regex: re.Pattern[str]


@dataclass
class Group:
    agents: list[str] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)
    crawl_delay: float | None = None


def _compile(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    rx = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
    return re.compile("^" + rx + ("$" if anchored else ""))


def parse_robots(text: str) -> list[Group]:
    groups: list[Group] = []
    current: Group | None = None
    last_was_agent = False
    for raw in re.split(r"[\r\n]+", text or ""):
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field_name, value = (p.strip() for p in line.split(":", 1))
        name = field_name.lower()
        if name == "user-agent":
            if current is None or not last_was_agent:
                current = Group()
                groups.append(current)
            current.agents.append(value.lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if current is None:
            continue
        if name in ("allow", "disallow"):
            if value == "":
                continue  # empty Disallow = allow all; empty Allow = no-op
            current.rules.append(Rule(name == "allow", value, _compile(value)))
        elif name == "crawl-delay":
            try:
                current.crawl_delay = float(value)
            except ValueError:
                pass
    return groups


@dataclass
class RobotsDecision:
    allowed: bool
    matched_rule: str | None = None
    crawl_delay: float | None = None


class RobotsPolicy:
    """Parsed robots.txt for one host, evaluated for one bot token."""

    def __init__(self, text: str | None, token: str, *, unreachable_allows: bool = True) -> None:
        self.token = token.lower()
        self.groups = parse_robots(text or "")
        self.no_file = text is None
        self.unreachable_allows = unreachable_allows

    def _group(self) -> Group | None:
        best: tuple[int, Group] | None = None
        for g in self.groups:
            for agent in g.agents:
                if agent == "*":
                    continue
                if agent in self.token or self.token in agent:
                    score = len(agent)
                    if best is None or score > best[0]:
                        best = (score, g)
        if best:
            return best[1]
        star = [g for g in self.groups if "*" in g.agents]
        if not star:
            return None
        merged = Group(agents=["*"])
        for g in star:  # several '*' groups are merged
            merged.rules += g.rules
            merged.crawl_delay = merged.crawl_delay or g.crawl_delay
        return merged

    def check(self, url: str) -> RobotsDecision:
        if self.no_file:
            return RobotsDecision(self.unreachable_allows)
        parsed = urlparse(url)
        path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        group = self._group()
        if group is None:
            return RobotsDecision(True)
        best: Rule | None = None
        for rule in group.rules:
            if rule.regex.match(path):
                if best is None or len(rule.pattern) > len(best.pattern) or (len(rule.pattern) == len(best.pattern) and rule.allow and not best.allow):
                    best = rule
        if best is None:
            return RobotsDecision(True, None, group.crawl_delay)
        return RobotsDecision(best.allow, best.pattern, group.crawl_delay)
