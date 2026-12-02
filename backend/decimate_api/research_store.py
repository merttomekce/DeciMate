from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import JSON, URL, ForeignKey, create_engine, event, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Connection
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .research_models import DecisionEvent, Research, ResearchSummary, now


class Base(DeclarativeBase):
    pass


class ResearchRow(Base):
    __tablename__ = "research"

    id: Mapped[str] = mapped_column(primary_key=True)
    revision: Mapped[int]
    updated_at: Mapped[datetime]
    snapshot: Mapped[dict] = mapped_column(JSON)


class BriefRevisionRow(Base):
    __tablename__ = "brief_revision"

    research_id: Mapped[str] = mapped_column(ForeignKey("research.id"), primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(unique=True)
    confirmation: Mapped[dict] = mapped_column(JSON)


def _write_brief_revisions(connection: Connection | Session, research: Research) -> None:
    confirmations = [
        entry for entry in research.history
        if entry.kind in ("brief_confirmed", "brief_changed") and entry.brief is not None
    ]
    rows = [
        {
            "research_id": research.id,
            "number": number,
            "event_id": entry.id,
            "confirmation": entry.model_dump(mode="json"),
        }
        for number, entry in enumerate(confirmations, start=1)
    ]
    if rows:
        connection.execute(
            insert(BriefRevisionRow).on_conflict_do_nothing(index_elements=["research_id", "number"]),
            rows,
        )


def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
    dbapi_connection.execute("PRAGMA foreign_keys = ON")


def _upgrade_schema(connection: Connection) -> None:
    connection.exec_driver_sql("BEGIN IMMEDIATE")
    version = connection.exec_driver_sql("PRAGMA user_version").scalar_one()
    if version == 1:
        return
    if version != 0:
        raise RuntimeError(f"Unsupported DeciMate database schema version: {version}")

    ResearchRow.__table__.create(connection, checkfirst=True)
    BriefRevisionRow.__table__.create(connection)
    for snapshot in connection.scalars(select(ResearchRow.snapshot)):
        _write_brief_revisions(connection, Research.model_validate(snapshot))
    connection.exec_driver_sql("PRAGMA user_version = 1")


class ResearchStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.engine = create_engine(URL.create("sqlite", database=str(path)))
        event.listen(self.engine, "connect", _enable_foreign_keys)

    def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.engine.begin() as connection:
            _upgrade_schema(connection)

    def close(self) -> None:
        self.engine.dispose()

    def create(self, research: Research) -> None:
        with Session(self.engine) as session:
            session.add(ResearchRow(
                id=research.id, revision=1, updated_at=now(), snapshot=research.model_dump(mode="json"),
            ))
            session.flush()
            _write_brief_revisions(session, research)
            session.commit()

    def get(self, research_id: str) -> tuple[Research, int] | None:
        with Session(self.engine) as session:
            row = session.get(ResearchRow, research_id)
            return (Research.model_validate(row.snapshot), row.revision) if row else None

    def list(self) -> list[ResearchSummary]:
        with Session(self.engine) as session:
            snapshots = session.scalars(select(ResearchRow.snapshot).order_by(ResearchRow.updated_at.desc()))
            return [
                ResearchSummary(id=data["id"], request=data["request"], category=data["brief"]["category"])
                for data in snapshots
            ]

    def list_brief_revisions(self, research_id: str) -> list[DecisionEvent]:
        with Session(self.engine) as session:
            confirmations = session.scalars(
                select(BriefRevisionRow.confirmation)
                .where(BriefRevisionRow.research_id == research_id)
                .order_by(BriefRevisionRow.number)
            )
            return [DecisionEvent.model_validate(confirmation) for confirmation in confirmations]

    def save(self, research: Research, revision: int) -> bool:
        with Session(self.engine) as session:
            result = session.execute(
                update(ResearchRow)
                .where(ResearchRow.id == research.id, ResearchRow.revision == revision)
                .values(revision=revision + 1, updated_at=now(), snapshot=research.model_dump(mode="json"))
            )
            if result.rowcount != 1:
                return False
            _write_brief_revisions(session, research)
            session.commit()
            return True
