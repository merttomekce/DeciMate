"""Category knowledge used to decide which follow-up questions matter.

A *slot* is a piece of information that can materially change product selection. A slot
is satisfied when an active requirement covers one of its attributes, when the usage
list covers it, or when the user explicitly said they have no preference.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .normalization import fold


@dataclass(frozen=True)
class Slot:
    key: str
    question: str
    importance: int
    covers: tuple[str, ...] = ()  # requirement attributes that satisfy this slot
    needs_usage: bool = False  # satisfied by a non-empty usage list
    applies: Callable[[set[str]], bool] | None = None  # given usage tags


@dataclass(frozen=True)
class CategoryProfile:
    name: str
    aliases: tuple[str, ...]
    slots: tuple[Slot, ...]
    preferred_attributes: tuple[str, ...] = field(default=())


_BUDGET = Slot("budget", "What is the maximum amount you want to spend (in TL)?", 100, ("price_try",))
_USAGE = Slot("usage", "What will you mainly use it for?", 85, needs_usage=True)

PROFILES: dict[str, CategoryProfile] = {
    "tv": CategoryProfile(
        "tv",
        ("tv", "television", "televizyon", "smart tv", "oled tv"),
        (
            _BUDGET,
            Slot("min_screen_size", "What is the smallest screen size you would accept (in inches)?", 90, ("screen_size_in",)),
            _USAGE,
            Slot("gaming", "For gaming, do you need 4K at 120 Hz / HDMI 2.1, or is 60 Hz fine?", 70, ("hdmi_2_1", "hdmi_2_1_ports", "refresh_rate_hz"), applies=lambda u: "gaming" in u),
            Slot("panel", "Do you have a panel-type preference (OLED, QLED, LED)? Say 'no preference' if not.", 40, ("panel_type",)),
            Slot("brand", "Any brand you prefer or want to avoid?", 20, ("brand",)),
        ),
        ("price_try", "screen_size_in", "refresh_rate_hz", "hdmi_2_1", "hdmi_ports", "panel_type", "resolution", "resolution_class", "vrr", "hdr_formats", "dolby_vision", "os"),
    ),
    "laptop": CategoryProfile(
        "laptop",
        ("laptop", "notebook", "dizustu", "dizustu bilgisayar", "ultrabook"),
        (
            _BUDGET,
            Slot("usage", "Which software or tasks will you run on it?", 90, needs_usage=True),
            Slot("portability", "How important is portability? Is there a maximum weight (kg) or a minimum battery life?", 70, ("weight_kg", "battery_hours")),
            Slot("performance", "Do you need a minimum amount of RAM or a dedicated GPU?", 65, ("ram_gb", "gpu_dedicated", "storage_gb")),
            Slot("screen", "Any screen-size preference (inches)?", 45, ("screen_size_in",)),
            Slot("os", "Do you need a specific operating system (Windows, macOS, Linux)?", 40, ("os",)),
        ),
        ("price_try", "ram_gb", "storage_gb", "cpu", "gpu", "weight_kg", "battery_hours", "screen_size_in", "os"),
    ),
    "headphones": CategoryProfile(
        "headphones",
        ("headphones", "headphone", "earbuds", "earphones", "kulaklik", "headset"),
        (
            _BUDGET,
            Slot("environment", "Where will you mostly use them (commute, office, gym, home)?", 85, needs_usage=True),
            Slot("connection", "Do they need to be wireless (Bluetooth), or is a cable fine?", 80, ("wireless",)),
            Slot("noise", "Is active noise cancelling important?", 60, ("noise_cancelling",)),
            Slot("comfort", "Which fit do you prefer (over-ear, on-ear, in-ear) and do you wear them for long sessions?", 55, ("fit",)),
            Slot("battery", "Do you need a minimum battery life (hours)?", 30, ("battery_hours",)),
        ),
        ("price_try", "wireless", "noise_cancelling", "battery_hours", "weight_kg"),
    ),
    "phone": CategoryProfile(
        "phone",
        ("phone", "smartphone", "telefon", "akilli telefon", "mobile phone"),
        (
            _BUDGET,
            _USAGE,
            Slot("os", "iOS or Android, or no preference?", 70, ("os",)),
            Slot("storage", "How much storage do you need (GB)?", 55, ("storage_gb",)),
            Slot("screen", "Any screen-size preference (inches)?", 40, ("screen_size_in",)),
        ),
        ("price_try", "os", "storage_gb", "ram_gb", "screen_size_in", "cpu", "camera_mp", "battery_mah", "battery_hours"),
    ),
}

GENERIC = CategoryProfile(
    "generic",
    (),
    (
        _BUDGET,
        _USAGE,
        Slot("must_haves", "Is there any feature or capability that is absolutely required?", 75, ("must_have",)),
        Slot("brand", "Any brand you prefer or want to avoid?", 20, ("brand",)),
    ),
)

_ALIAS = {fold(a): p.name for p in PROFILES.values() for a in p.aliases}
_ALIAS_SORTED = sorted(_ALIAS, key=len, reverse=True)

CRITICAL_IMPORTANCE = 60
CANONICAL_HINTS: dict[str, list[str]] = {p.name: list(p.preferred_attributes) for p in PROFILES.values()} | {"generic": ["price_try", "brand"]}


def detect_category(text: str) -> str | None:
    t = f" {fold(text)} "
    for alias in _ALIAS_SORTED:
        if f" {alias} " in t or f" {alias}s " in t:
            return _ALIAS[alias]
    return None


def profile_for(category: str | None) -> CategoryProfile:
    return PROFILES.get(fold(category or ""), GENERIC)


def missing_slots(
    category: str | None,
    usage_tags: set[str],
    has_usage: bool,
    requirement_attributes: set[str],
    answered_slots: set[str],
    asked_slots: set[str],
    limit: int,
) -> list[Slot]:
    """Highest-importance unsatisfied slots that were not already asked. Pure function."""
    profile = profile_for(category)
    out: list[Slot] = []
    for slot in sorted(profile.slots, key=lambda s: -s.importance):
        if slot.key in answered_slots or slot.key in asked_slots:
            continue
        if slot.applies and not slot.applies(usage_tags):
            continue
        if slot.needs_usage and has_usage:
            continue
        if any(a in requirement_attributes for a in slot.covers):
            continue
        out.append(slot)
        if len(out) >= limit:
            break
    return out


def unresolved_slots(
    category: str | None,
    usage_tags: set[str],
    has_usage: bool,
    requirement_attributes: set[str],
    answered_slots: set[str],
) -> list[Slot]:
    """Every slot still open, including ones already asked (for the brief's 'unresolved' list)."""
    return missing_slots(category, usage_tags, has_usage, requirement_attributes, answered_slots, set(), 999)


def is_ready_for_research(
    category: str | None,
    usage_tags: set[str],
    has_usage: bool,
    requirement_attributes: set[str],
    answered_slots: set[str],
) -> bool:
    """True once we know the category, have at least one requirement, and no high-importance slot remains open."""
    if not category or not requirement_attributes:
        return False
    open_slots = unresolved_slots(category, usage_tags, has_usage, requirement_attributes, answered_slots)
    return not any(s.importance >= CRITICAL_IMPORTANCE for s in open_slots)
