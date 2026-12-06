from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import JSON, URL, create_engine, func, select, update
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .research_models import Research, ResearchSummary, now


class Base(DeclarativeBase):
    pass


class ResearchRow(Base):
    __tablename__ = "research"

    id: Mapped[str] = mapped_column(primary_key=True)
    revision: Mapped[int]
    updated_at: Mapped[datetime]
    snapshot: Mapped[dict] = mapped_column(JSON)
    owner: Mapped[str] = mapped_column(server_default="")
    created_at: Mapped[datetime | None] = mapped_column(default=None)


class ResearchStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.engine = create_engine(URL.create("sqlite", database=str(path)))

    def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            Base.metadata.create_all(connection)
            columns = connection.exec_driver_sql("PRAGMA table_info(research)").fetchall()
            if not any(column[1] == "owner" for column in columns):
                connection.exec_driver_sql("ALTER TABLE research ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
            if not any(column[1] == "created_at" for column in columns):
                connection.exec_driver_sql("ALTER TABLE research ADD COLUMN created_at TIMESTAMP")
            connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_research_owner_updated ON research (owner, updated_at)")

    def close(self) -> None:
        self.engine.dispose()

    def create(self, research: Research, owner: str = "") -> None:
        ts = now()
        with Session(self.engine) as session:
            session.add(ResearchRow(
                id=research.id, revision=1, updated_at=ts, snapshot=research.model_dump(mode="json"),
                owner=owner, created_at=ts,
            ))
            session.commit()

    def get(self, research_id: str, owner: str = "") -> tuple[Research, int] | None:
        with Session(self.engine) as session:
            row = session.scalar(select(ResearchRow).where(ResearchRow.id == research_id, ResearchRow.owner == owner))
            return (Research.model_validate(row.snapshot), row.revision) if row else None

    def list(self, owner: str = "") -> list[ResearchSummary]:
        with Session(self.engine) as session:
            snapshots = session.scalars(
                select(ResearchRow.snapshot).where(ResearchRow.owner == owner).order_by(ResearchRow.updated_at.desc()),
            )
            return [self._summary(data) for data in snapshots if not data.get("test", False)]

    @staticmethod
    def _summary(data: dict) -> ResearchSummary:
        items = data.get("candidates", [])
        if all("on_shortlist" in item for item in items):
            shortlisted = sum(item["on_shortlist"] for item in items)
        else:
            shortlisted = sum(item.on_shortlist for item in Research.model_validate(data).candidates)
        return ResearchSummary(id=data["id"], request=data["request"], category=data["brief"]["category"], shortlisted=shortlisted)

    def totals(self) -> tuple[int, int]:
        with Session(self.engine) as session:
            total, completed = session.execute(select(
                func.count(ResearchRow.id), func.coalesce(func.sum(ResearchRow.snapshot["researched"].as_boolean()), 0),
            )).one()
            return total, completed

    def recent_for_audit(self, offset: int) -> list[tuple[Research, datetime]]:
        with Session(self.engine) as session:
            rows = session.execute(
                select(ResearchRow.snapshot, ResearchRow.updated_at).order_by(ResearchRow.updated_at.desc(), ResearchRow.id)
                .limit(31).offset(offset),
            ).all()
            return [(Research.model_validate(snapshot), updated_at) for snapshot, updated_at in rows]

    def get_for_audit(self, research_id: str) -> tuple[Research, str] | None:
        with Session(self.engine) as session:
            row = session.execute(select(ResearchRow.snapshot, ResearchRow.owner).where(ResearchRow.id == research_id)).one_or_none()
            return (Research.model_validate(row.snapshot), row.owner) if row else None

    def save(self, research: Research, revision: int, owner: str = "") -> bool:
        with Session(self.engine) as session:
            result = session.execute(
                update(ResearchRow)
                .where(ResearchRow.id == research.id, ResearchRow.revision == revision, ResearchRow.owner == owner)
                .values(revision=revision + 1, updated_at=now(), snapshot=research.model_dump(mode="json"))
            )
            session.commit()
            return result.rowcount == 1
