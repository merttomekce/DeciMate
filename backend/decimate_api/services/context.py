from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from ..config import Settings
from ..db.models import Candidate, Research, utcnow
from ..domain.engine import Policy
from .errors import NotFound


@dataclass
class Ctx:
    db: Session
    settings: Settings
    clock: Callable[[], datetime] = utcnow

    @property
    def now(self) -> datetime:
        return self.clock()

    @property
    def policy(self) -> Policy:
        from datetime import timedelta

        return Policy(
            price_freshness=timedelta(hours=self.settings.price_freshness_hours),
            min_confidence=self.settings.min_evidence_confidence,
        )

    def research(self, research_id: str, owner_id: str | None = None) -> Research:
        r = self.db.get(Research, research_id)
        if r is None or (owner_id is not None and r.owner_id != owner_id):
            raise NotFound("Research session")
        return r

    def candidate(self, research_id: str, candidate_id: str) -> Candidate:
        c = self.db.get(Candidate, candidate_id)
        if c is None or c.research_id != research_id:
            raise NotFound("Candidate")
        return c
