from __future__ import annotations

from decimate_api.domain.categories import missing_slots, unresolved_slots
from decimate_api.domain.enums import Operator, RequirementKind
from decimate_api.domain.extraction import extract_for_slot, extract_requirements, usage_tags
from decimate_api.domain.normalization import normalize_spec, parse_number

TEXT = "I need a TV for PS5 and movies. My maximum budget is 30,000 TL."


def by_attr(ex, attr):  # noqa: ANN001, ANN201
    return next((r for r in ex.requirements if r.attribute == attr), None)


def test_extracts_category_usage_and_budget_from_natural_language() -> None:
    ex = extract_requirements(TEXT)
    assert ex.category == "tv"
    assert {"gaming", "movies", "PS5"} <= set(ex.usage)
    budget = by_attr(ex, "price_try")
    assert (budget.operator, budget.value, budget.kind) == (Operator.LTE, 30000, RequirementKind.HARD)


def test_console_usage_infers_hdmi21_only_as_labelled_preference() -> None:
    hdmi = by_attr(extract_requirements(TEXT), "hdmi_2_1")
    assert hdmi.kind == RequirementKind.PREFERENCE
    assert hdmi.source == "inferred"


def test_hard_vs_preference_classification() -> None:
    ex = extract_requirements("I need a laptop with at least 16GB RAM and it must weigh under 1.5 kg. I'd prefer a dedicated GPU, ideally OLED. Budget up to 45k TL.")
    assert by_attr(ex, "ram_gb").kind == RequirementKind.HARD
    w = by_attr(ex, "weight_kg")
    assert (w.kind, w.operator, w.value) == (RequirementKind.HARD, Operator.LTE, 1.5)
    assert by_attr(ex, "gpu_dedicated").kind == RequirementKind.PREFERENCE
    assert by_attr(ex, "panel_type").kind == RequirementKind.PREFERENCE
    assert by_attr(ex, "price_try").value == 45000


def test_screen_size_qualifiers() -> None:
    assert by_attr(extract_requirements("TV at least 55 inch"), "screen_size_in").kind == RequirementKind.HARD
    bare = by_attr(extract_requirements("I want a 55 inch TV"), "screen_size_in")
    assert bare.kind == RequirementKind.PREFERENCE  # not silently made mandatory
    assert by_attr(extract_requirements("minimum 139 cm screen"), "screen_size_in").value == 54.7


def test_turkish_budget_phrase() -> None:
    ex = extract_requirements("Bana 55 inç televizyon lazım, en fazla 25.000 TL")
    assert ex.category == "tv"
    assert by_attr(ex, "price_try").value == 25000


def test_missing_information_drives_relevant_follow_up_questions() -> None:
    ex = extract_requirements(TEXT)
    attrs = {r.attribute for r in ex.requirements}
    slots = missing_slots("tv", usage_tags(ex.usage), bool(ex.usage), attrs, set(), set(), 3)
    keys = [s.key for s in slots]
    assert "budget" not in keys and "usage" not in keys  # already given: never asked again
    assert keys[0] == "min_screen_size"  # highest-importance missing item
    assert len(keys) <= 3


def test_questions_adapt_to_category_and_are_not_repeated() -> None:
    lap = [s.key for s in missing_slots("laptop", set(), False, set(), set(), set(), 5)]
    hp = [s.key for s in missing_slots("headphones", set(), False, set(), set(), set(), 5)]
    assert "portability" in lap and "connection" not in lap
    assert "connection" in hp and "portability" not in hp
    asked = {"budget"}
    assert "budget" not in [s.key for s in missing_slots("laptop", set(), False, set(), set(), asked, 5)]
    # explicit "no preference" closes a slot, but it stays visible in the brief's unresolved list only if unanswered
    assert "panel" not in [s.key for s in unresolved_slots("tv", set(), False, set(), {"panel"})]


def test_short_answers_map_to_the_asked_slot() -> None:
    d = extract_for_slot("min_screen_size", "55", "tv")[0]
    assert (d.attribute, d.operator, d.value, d.kind) == ("screen_size_in", Operator.GTE, 55, RequirementKind.HARD)


def test_number_and_spec_normalization() -> None:
    assert parse_number("29.999,00 TL") == 29999.0
    assert parse_number("30,000") == 30000
    assert parse_number("54.6") == 54.6
    s = normalize_spec("Ekran Boyutu", "139 cm (55\")")
    assert (s.key, s.value) == ("screen_size_in", 55.0)
    assert normalize_spec("Fiyat", "29.999,00 TL").value == 29999.0
    assert normalize_spec("Price", "$599") is None  # no silent currency conversion
    assert normalize_spec("HDMI 2.1", "Var").value is True
    assert normalize_spec("Weight", "1450 g").value == 1.45
