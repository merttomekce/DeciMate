from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from decimate_api.config import Settings
from decimate_api.db.models import Owner, Research, make_engine, make_session_factory
from decimate_api.domain.enums import EvidenceKind, Operator, RequirementKind, SourceType
from decimate_api.domain.extraction import RequirementDraft
from decimate_api.services import brief_service, decision_service, evidence_service
from decimate_api.services.context import Ctx


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kw) -> None:  # noqa: ANN003
        self.now += timedelta(**kw)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def settings(tmp_path) -> Settings:  # noqa: ANN001
    return Settings(database_url="sqlite:///:memory:", qdrant_url=None, qdrant_path=None, price_freshness_hours=24, _env_file=None)


@pytest.fixture
def ctx(settings: Settings, clock: Clock):  # noqa: ANN201
    engine = make_engine(settings.database_url)
    db = make_session_factory(engine)()
    yield Ctx(db, settings, clock)
    db.close()


def new_research(ctx: Ctx, category: str | None = "tv") -> Research:
    owner = Owner(token_hash="h" + str(id(ctx)))
    ctx.db.add(owner)
    ctx.db.flush()
    r = Research(owner_id=owner.id, category=category, created_at=ctx.now)
    ctx.db.add(r)
    ctx.db.flush()
    return r


def hard(attr: str, op: Operator, value, unit=None, label="") -> RequirementDraft:  # noqa: ANN001
    return RequirementDraft(attribute=attr, label=label or attr, kind=RequirementKind.HARD, operator=op, value=value, unit=unit)


def pref(attr: str, op: Operator, value, unit=None, label="") -> RequirementDraft:  # noqa: ANN001
    return RequirementDraft(attribute=attr, label=label or attr, kind=RequirementKind.PREFERENCE, operator=op, value=value, unit=unit)


def confirmed_tv(ctx: Ctx, budget: float = 30000, min_size: float = 55):  # noqa: ANN201
    r = new_research(ctx)
    brief_service.apply_drafts(ctx, r, [
        hard("price_try", Operator.LTE, budget, "TRY", "Price (TRY)"),
        hard("screen_size_in", Operator.GTE, min_size, "in", "Screen size (in)"),
        pref("hdmi_2_1", Operator.IS_TRUE, True, label="HDMI 2.1"),
        pref("panel_type", Operator.INCLUDES, "OLED", label="Panel type"),
    ], "test")
    brief_service.confirm_brief(ctx, r)
    return r


def add_tv(ctx: Ctx, r: Research, name: str, *, size=None, price=None, hdmi=None, panel=None, source=SourceType.MANUFACTURER, url="https://example.com/"):  # noqa: ANN001, ANN201
    c = decision_service.add_candidate(ctx, r, name)
    ev = lambda kind, key, val: evidence_service.add_evidence(  # noqa: E731
        ctx, r, c, kind=kind, key=key, value=val, source_type=source, source_url=url + c.id, passage=f"{key}: {val}", reevaluate=False)
    if size is not None:
        ev(EvidenceKind.SPEC, "screen_size_in", size)
    if price is not None:
        ev(EvidenceKind.OFFER, "price_try", price)
    if hdmi is not None:
        ev(EvidenceKind.SPEC, "hdmi_2_1", hdmi)
    if panel is not None:
        ev(EvidenceKind.SPEC, "panel_type", panel)
    decision_service.reevaluate_candidate(ctx, r, c)
    return c
