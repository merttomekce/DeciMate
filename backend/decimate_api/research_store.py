from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import JSON, URL, create_engine, inspect, func, select, update, delete
from sqlalchemy import ForeignKey, ForeignKeyConstraint, Index
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Connection
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .decisions import refresh_brand_checks
from .listings import listing_library, listings, private_listing_ids, refresh_availability
from .scraping.amazon_identity import conflicting_asin
from .research_models import Research, ResearchSummary, SourceDocument, SourcePassage, now
from .source_store import (current_source, evidence_documents, prune_expired_live_documents,
                           read_passages, record_documents, replace_live_source_documents, source_tables)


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


def _write_shared_rows(connection: Connection | Session, research: Research) -> None:
    _write_brief_revisions(connection, research)
    current_evidence = {item.id for candidate in research.candidates for item in candidate.evidence}
    stale = delete(EvidenceRow).where(EvidenceRow.research_id == research.id)
    if current_evidence:
        stale = stale.where(EvidenceRow.evidence_id.not_in(current_evidence))
    connection.execute(stale)
    for candidate in research.candidates:
        row = insert(CandidateRow).values(
            research_id=research.id, candidate_id=candidate.id, model_code=candidate.model_code,
            candidate=candidate.model_dump(mode="json"),
        )
        connection.execute(row.on_conflict_do_update(
            index_elements=["research_id", "candidate_id"],
            set_={"model_code": row.excluded.model_code, "candidate": row.excluded.candidate},
        ))
        for observation in candidate.evidence:
            evidence = insert(EvidenceRow).values(
                research_id=research.id, evidence_id=observation.id, candidate_id=candidate.id,
                observation=observation.model_dump(mode="json"),
            )
            connection.execute(evidence.on_conflict_do_update(
                index_elements=["research_id", "evidence_id"],
                set_={"candidate_id": evidence.excluded.candidate_id, "observation": evidence.excluded.observation},
            ))


def _buyer_snapshot(data: dict, private_ids: set[str]) -> dict:
    # Older searches may contain listings that are now private or the buyer's own offers.
    candidates = data.get("candidates", [])
    private_candidates = {c["id"] for c in candidates if c.get("listing_id") in private_ids}
    hidden = private_candidates | {c["id"] for c in candidates if c.get("own_listing") and c.get("listing_id")}
    if not hidden:
        return data
    return {
        **data,
        "candidates": [c for c in candidates if c["id"] not in hidden],
        "selection": None if data.get("selection") in hidden else data.get("selection"),
        "history": [event for event in data.get("history", []) if event.get("candidate_id") not in private_candidates],
    }


def _visible_documents(research_id: str):
    owner = select(ResearchRow.owner).where(ResearchRow.id == research_id).scalar_subquery()
    private_candidates = private_listing_ids(owner).with_only_columns("secondhand-" + listings.c.id)
    return (documents.c.research_id == research_id) & documents.c.candidate_id.not_in(private_candidates)


class ResearchStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.engine = create_engine(URL.create("sqlite", database=str(path)))

    def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            existing = set(inspect(connection).get_table_names())
            Base.metadata.create_all(connection)
            listings.create(connection, checkfirst=True)
            listing_library.create(connection, checkfirst=True)
            listing_columns = {column["name"] for column in inspect(connection).get_columns(listings.name)}
            if "shared" not in listing_columns:
                connection.exec_driver_sql("ALTER TABLE secondhand_listing ADD COLUMN shared BOOLEAN NOT NULL DEFAULT 0")
            if "withdrawn" not in listing_columns:
                connection.exec_driver_sql("ALTER TABLE secondhand_listing ADD COLUMN withdrawn BOOLEAN NOT NULL DEFAULT 0")
            columns = connection.exec_driver_sql("PRAGMA table_info(research)").fetchall()
            if not any(column[1] == "owner" for column in columns):
                connection.exec_driver_sql("ALTER TABLE research ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
            if not any(column[1] == "created_at" for column in columns):
                connection.exec_driver_sql("ALTER TABLE research ADD COLUMN created_at TIMESTAMP")
            connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_research_owner_updated ON research (owner, updated_at)")

            if "rag_document" not in existing:
                if {"source_document", "source_passage"} <= existing:
                    for target, legacy in ((documents, "source_document"), (passages, "source_passage")):
                        columns = ", ".join(target.columns.keys())
                        connection.exec_driver_sql(
                            f"INSERT INTO {target.name} ({columns}) SELECT {columns} FROM {legacy}"
                        )
            if not {"rag_document", "brief_revision", "research_candidate", "research_evidence"} <= existing:
                for snapshot in connection.scalars(select(ResearchRow.snapshot)):
                    research = Research.model_validate(snapshot)
                    _write_shared_rows(connection, research)
                    record_documents(connection, research, evidence_documents(research), documents, passages)

    def indexed_sources_for_audit(self, research_id: str) -> dict[str, list[dict]]:
        sources = {}
        with Session(self.engine) as session:
            rows = session.execute(select(documents.c.candidate_id, documents.c.kind, documents.c.source_url,
                                          documents.c.checked_at, documents.c.text)
                                   .where(_visible_documents(research_id))
                                   .order_by(documents.c.checked_at.desc(), documents.c.id)).mappings()
            for row in rows:
                sources.setdefault(row["candidate_id"], []).append(dict(row))
        return sources

    def document_counts(self, research_id: str) -> dict[str, dict[str, int]]:
        counts = {}
        with Session(self.engine) as session:
            rows = session.execute(select(documents.c.candidate_id, documents.c.kind,
                                          documents.c.mode, documents.c.checked_at)
                                   .where(_visible_documents(research_id))
                                   )
            for candidate_id, kind, mode, checked_at in rows:
                if current_source(kind, mode, checked_at):
                    by_kind = counts.setdefault(candidate_id, {})
                    by_kind[kind] = by_kind.get(kind, 0) + 1
        return counts

    def list_passages(self, research_id: str, owner: str, model_code: str) -> list[SourcePassage] | None:
        with Session(self.engine) as session:
            owned = session.scalar(select(ResearchRow.id).where(
                ResearchRow.id == research_id, ResearchRow.owner == owner,
            ))
            if owned is None:
                return None
            private = {"secondhand-" + identifier for identifier in session.scalars(private_listing_ids(owner))}
            return [record for record in read_passages(session, research_id, model_code, documents, passages)
                    if record.candidate_id not in private]

    def close(self) -> None:
        self.engine.dispose()

    def create(self, research: Research, owner: str = "") -> None:
        ts = now()
        with Session(self.engine) as session:
            session.add(ResearchRow(
                id=research.id, revision=1, updated_at=ts, created_at=ts, snapshot=research.model_dump(mode="json"), owner=owner,
            ))
            session.flush()
            _write_shared_rows(session, research)
            record_documents(session, research, evidence_documents(research), documents, passages)
            prune_expired_live_documents(session, research.id, documents, passages)
            session.commit()

    def get(self, research_id: str, owner: str = "") -> tuple[Research, int] | None:
        with Session(self.engine) as session:
            row = session.scalar(select(ResearchRow).where(ResearchRow.id == research_id, ResearchRow.owner == owner))
            if row is None:
                return None
            private = set(session.scalars(private_listing_ids(owner)))
            state = Research.model_validate(_buyer_snapshot(row.snapshot, private))
            # Older discovery runs could merge sibling Amazon variants by series name.
            ambiguous = {c.id: c for c in state.candidates if c.average_review_rating is not None
                         and any(conflicting_asin(c.model_code, url) for url in c.source_urls)}
            if ambiguous:
                rows = session.execute(select(documents.c.candidate_id, documents.c.source_url)
                                       .where(documents.c.research_id == research_id, documents.c.kind == "rating",
                                              documents.c.candidate_id.in_(ambiguous)))
                for cid, url in rows:
                    if conflicting_asin(ambiguous[cid].model_code, url):
                        ambiguous[cid].average_review_rating = None
                        ambiguous[cid].review_count = None
            refresh_availability(session, state)
            refresh_brand_checks(state)
            return state, row.revision

    def list(self, owner: str = "") -> list[ResearchSummary]:
        with Session(self.engine) as session:
            snapshots = session.scalars(
                select(ResearchRow.snapshot).where(ResearchRow.owner == owner).order_by(ResearchRow.updated_at.desc()),
            )
            private = set(session.scalars(private_listing_ids(owner)))
            return [self._summary(_buyer_snapshot(data, private)) for data in snapshots if not data.get("test", False)]

    def delete(self, research_id: str, owner: str = "") -> bool:
        with Session(self.engine) as session, session.begin():
            row = session.get(ResearchRow, research_id)
            if row is None or row.owner != owner:
                return False
            doc_ids = select(documents.c.id).where(documents.c.research_id == research_id)
            session.execute(delete(passages).where(passages.c.document_id.in_(doc_ids)))
            session.execute(delete(documents).where(documents.c.research_id == research_id))
            session.execute(delete(EvidenceRow).where(EvidenceRow.research_id == research_id))
            session.execute(delete(CandidateRow).where(CandidateRow.research_id == research_id))
            session.execute(delete(BriefRevisionRow).where(BriefRevisionRow.research_id == research_id))
            session.delete(row)
            return True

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
            if row is None:
                return None
            private = set(session.scalars(private_listing_ids(row.owner)))
            return Research.model_validate(_buyer_snapshot(row.snapshot, private)), row.owner

    def save(self, research: Research, revision: int, owner: str = "", *,
             sources: list[tuple[str, SourceDocument]] | None = None,
             refreshed_source_hosts: set[tuple[str, str]] | None = None) -> bool:
        with Session(self.engine) as session:
            result = session.execute(
                update(ResearchRow)
                .where(ResearchRow.id == research.id, ResearchRow.revision == revision, ResearchRow.owner == owner)
                .values(revision=revision + 1, updated_at=now(), snapshot=research.model_dump(mode="json"))
            )
            if result.rowcount != 1:
                return False
            _write_shared_rows(session, research)
            replace_live_source_documents(session, research.id, refreshed_source_hosts or set(), documents, passages)
            record_documents(session, research, evidence_documents(research) + (sources or []), documents, passages)
            prune_expired_live_documents(session, research.id, documents, passages)
            session.commit()
            return True
