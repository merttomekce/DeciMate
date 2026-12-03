from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import JSON, URL, ForeignKey, ForeignKeyConstraint, Index, create_engine, event, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Connection
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .research_models import Candidate, DecisionEvent, Evidence, Research, ResearchSummary, SourceDocument, SourcePassage, now
from .source_store import read_passages, record_documents, source_tables


class Base(DeclarativeBase):
    pass


class ResearchRow(Base):
    __tablename__ = "research"

    id: Mapped[str] = mapped_column(primary_key=True)
    revision: Mapped[int]
    updated_at: Mapped[datetime]
    snapshot: Mapped[dict] = mapped_column(JSON)
    owner: Mapped[str] = mapped_column(server_default="")


documents, passages = source_tables(Base.metadata)


class BriefRevisionRow(Base):
    __tablename__ = "brief_revision"

    research_id: Mapped[str] = mapped_column(ForeignKey("research.id"), primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(unique=True)
    confirmation: Mapped[dict] = mapped_column(JSON)


class CandidateRow(Base):
    __tablename__ = "research_candidate"
    __table_args__ = (Index("ix_research_candidate_model", "research_id", "model_code"),)

    research_id: Mapped[str] = mapped_column(ForeignKey("research.id"), primary_key=True)
    candidate_id: Mapped[str] = mapped_column(primary_key=True)
    model_code: Mapped[str | None]
    candidate: Mapped[dict] = mapped_column(JSON)


class EvidenceRow(Base):
    __tablename__ = "research_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["research_id", "candidate_id"],
            ["research_candidate.research_id", "research_candidate.candidate_id"],
        ),
    )

    research_id: Mapped[str] = mapped_column(primary_key=True)
    evidence_id: Mapped[str] = mapped_column(primary_key=True)
    candidate_id: Mapped[str]
    observation: Mapped[dict] = mapped_column(JSON)


def _write_candidates_and_evidence(connection: Connection | Session, research: Research) -> None:
    if not research.candidates:
        return
    statement = insert(CandidateRow)
    connection.execute(
        statement.on_conflict_do_update(
            index_elements=["research_id", "candidate_id"],
            set_={"model_code": statement.excluded.model_code, "candidate": statement.excluded.candidate},
        ),
        [
            {
                "research_id": research.id,
                "candidate_id": candidate.id,
                "model_code": candidate.model_code,
                "candidate": candidate.model_dump(mode="json"),
            }
            for candidate in research.candidates
        ],
    )
    existing = {
        evidence_id: (candidate_id, Evidence.model_validate(observation).model_dump(mode="json"))
        for evidence_id, candidate_id, observation in connection.execute(
            select(EvidenceRow.evidence_id, EvidenceRow.candidate_id, EvidenceRow.observation)
            .where(EvidenceRow.research_id == research.id)
        )
    }
    new_observations = []
    for candidate in research.candidates:
        for observation in candidate.evidence:
            payload = observation.model_dump(mode="json")
            record = (candidate.id, payload)
            if observation.id in existing:
                if existing[observation.id] != record:
                    raise ValueError(f"Evidence ID {observation.id} already identifies a different observation.")
                continue
            existing[observation.id] = record
            new_observations.append({
                "research_id": research.id,
                "evidence_id": observation.id,
                "candidate_id": candidate.id,
                "observation": payload,
            })
    if new_observations:
        connection.execute(insert(EvidenceRow), new_observations)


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
    if version == 4:
        return
    if version in (0, 1):
        _upgrade_to_v2(connection, version)
    elif version not in (2, 3):
        raise RuntimeError(f"Unsupported DeciMate database schema version: {version}")
    if version < 3:
        documents.create(connection)
        passages.create(connection)
    columns = connection.exec_driver_sql("PRAGMA table_info(research)").fetchall()
    if not any(column[1] == "owner" for column in columns):
        connection.exec_driver_sql("ALTER TABLE research ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
    connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_research_owner_updated ON research (owner, updated_at)")
    connection.exec_driver_sql("PRAGMA user_version = 4")


def _upgrade_to_v2(connection: Connection, version: int) -> None:
    if version == 0:
        ResearchRow.__table__.create(connection, checkfirst=True)
        BriefRevisionRow.__table__.create(connection)
    CandidateRow.__table__.create(connection)
    EvidenceRow.__table__.create(connection)
    for snapshot in connection.scalars(select(ResearchRow.snapshot)):
        research = Research.model_validate(snapshot)
        if version == 0:
            _write_brief_revisions(connection, research)
        _write_candidates_and_evidence(connection, research)
    connection.exec_driver_sql("PRAGMA user_version = 2")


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

    def create(self, research: Research, owner: str = "") -> None:
        with Session(self.engine) as session:
            session.add(ResearchRow(
                id=research.id, revision=1, updated_at=now(), snapshot=research.model_dump(mode="json"), owner=owner,
            ))
            session.flush()
            _write_brief_revisions(session, research)
            _write_candidates_and_evidence(session, research)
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

    def get_candidate(self, research_id: str, candidate_id: str) -> Candidate | None:
        with Session(self.engine) as session:
            row = session.get(CandidateRow, (research_id, candidate_id))
            return Candidate.model_validate(row.candidate) if row else None

    def find_candidates_by_model(self, research_id: str, model_code: str) -> list[Candidate]:
        with Session(self.engine) as session:
            records = session.scalars(
                select(CandidateRow.candidate)
                .where(CandidateRow.research_id == research_id, CandidateRow.model_code == model_code)
                .order_by(CandidateRow.candidate_id)
            )
            return [Candidate.model_validate(record) for record in records]

    def get_evidence(self, research_id: str, evidence_id: str) -> Evidence | None:
        with Session(self.engine) as session:
            row = session.get(EvidenceRow, (research_id, evidence_id))
            return Evidence.model_validate(row.observation) if row else None

    def list_passages(self, research_id: str, model_code: str) -> list[SourcePassage]:
        with Session(self.engine) as session:
            return read_passages(session, research_id, model_code, documents, passages)

    def save(self, research: Research, revision: int,
             owner: str = "", *, sources: list[tuple[str, SourceDocument]] | None = None) -> bool:
        with Session(self.engine) as session:
            result = session.execute(
                update(ResearchRow)
                .where(ResearchRow.id == research.id, ResearchRow.revision == revision, ResearchRow.owner == owner)
                .values(revision=revision + 1, updated_at=now(), snapshot=research.model_dump(mode="json"))
            )
            if result.rowcount != 1:
                return False
            _write_brief_revisions(session, research)
            _write_candidates_and_evidence(session, research)
            if sources:
                record_documents(session, research, sources, documents, passages)
            session.commit()
            return True
