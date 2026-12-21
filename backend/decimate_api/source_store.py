import json
import re
from datetime import datetime, timedelta
from hashlib import sha256
from urllib.parse import urlparse

from sqlalchemy import Column, ForeignKey, Index, Integer, MetaData, String, Table, select, delete
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session
from pydantic import ValidationError

from .research_models import Research, SourceDocument, SourcePassage, now
from .scraping.amazon_identity import conflicting_asin

LIVE_MAX_AGE = {"offer": timedelta(days=1), "specification": timedelta(days=30),
                "review": timedelta(days=30), "rating": timedelta(days=30)}


def current_source(kind: str, mode: str, checked_at: datetime | str) -> bool:
    if mode != "live":
        return True
    try:
        observed = (datetime.fromisoformat(checked_at.replace("Z", "+00:00"))
                    if isinstance(checked_at, str) else checked_at)
        return observed >= now() - LIVE_MAX_AGE[kind]
    except (TypeError, ValueError, KeyError):
        return False


def source_tables(metadata: MetaData) -> tuple[Table, Table]:
    documents = Table(
        "rag_document", metadata,
        Column("id", String, primary_key=True),
        Column("research_id", String, ForeignKey("research.id"), nullable=False),
        Column("candidate_id", String, nullable=False),
        Column("model_code", String, nullable=False),
        Column("source_url", String, nullable=False),
        Column("checked_at", String, nullable=False),
        Column("kind", String, nullable=False),
        Column("mode", String, nullable=False),
        Column("text", String, nullable=False),
        Index("ix_rag_document_model", "research_id", "model_code"),
    )
    passages = Table(
        "rag_passage", metadata,
        Column("id", String, primary_key=True),
        Column("document_id", ForeignKey(documents.c.id), nullable=False, index=True),
        Column("position", Integer, nullable=False),
        Column("text", String, nullable=False),
    )
    return documents, passages


def record_documents(session: Session | Connection, research: Research, sources: list[tuple[str, SourceDocument]],
                     documents: Table, passages: Table) -> None:
    models = {candidate.id: candidate.model_code or (candidate.id if candidate.listing_id else None)
              for candidate in research.candidates}
    for candidate_id, source in sources:
        if not research.confirmed or models.get(candidate_id) != source.model_code:
            raise ValueError("Source requires a confirmed brief and an exact candidate model match.")
        if source.kind in {"rating", "review"} and conflicting_asin(source.model_code, str(source.source_url)):
            continue
        row = source.model_dump(mode="json")
        row.update(research_id=research.id, candidate_id=candidate_id)
        document_id = sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        inserted = session.execute(insert(documents).values(id=document_id, **row).on_conflict_do_nothing())
        if inserted.rowcount == 0:
            continue
        paragraphs = re.split(r"\r?\n[ \t]*\r?\n", source.text)
        for position, paragraph in enumerate(filter(str.strip, paragraphs), start=1):
            session.execute(insert(passages).values(
                id=f"{document_id}-{position}", document_id=document_id,
                position=position, text=paragraph.strip(),
            ).on_conflict_do_nothing())


def replace_live_source_documents(session: Session | Connection, research_id: str,
                                  refreshed: set[tuple[str, str]], documents: Table, passages: Table) -> None:
    """Retire live documents only for product detail hosts successfully checked again."""
    if not refreshed:
        return
    candidates = {candidate_id for candidate_id, _ in refreshed}
    rows = session.execute(select(documents.c.id, documents.c.candidate_id, documents.c.source_url)
                           .where(documents.c.research_id == research_id,
                                  documents.c.candidate_id.in_(candidates),
                                  documents.c.mode == "live")).all()
    stale_ids = [identifier for identifier, candidate_id, url in rows
                 if (candidate_id, urlparse(url).hostname or "") in refreshed]
    if stale_ids:
        session.execute(delete(passages).where(passages.c.document_id.in_(stale_ids)))
        session.execute(delete(documents).where(documents.c.id.in_(stale_ids)))


def prune_expired_live_documents(session: Session | Connection, research_id: str,
                                 documents: Table, passages: Table) -> None:
    rows = session.execute(select(documents.c.id, documents.c.kind, documents.c.mode,
                                  documents.c.checked_at).where(documents.c.research_id == research_id,
                                                                documents.c.mode == "live")).all()
    expired = [identifier for identifier, kind, mode, checked_at in rows
               if not current_source(kind, mode, checked_at)]
    if expired:
        session.execute(delete(passages).where(passages.c.document_id.in_(expired)))
        session.execute(delete(documents).where(documents.c.id.in_(expired)))


def read_passages(session: Session, research_id: str, model_code: str,
                  documents: Table, passages: Table) -> list[SourcePassage]:
    statement = select(
        passages, documents.c.model_code, documents.c.source_url, documents.c.checked_at,
        documents.c.candidate_id, documents.c.mode, documents.c.kind,
    ).join_from(passages, documents).where(
        documents.c.research_id == research_id, documents.c.model_code == model_code,
    ).order_by(documents.c.id, passages.c.position)
    return [passage for row in session.execute(statement).mappings()
            if current_source(row["kind"], row["mode"], row["checked_at"])
            and not (row["kind"] in {"rating", "review"} and conflicting_asin(model_code, row["source_url"]))
            for passage in [SourcePassage.model_validate(row)]]


def evidence_documents(research: Research) -> list[tuple[str, SourceDocument]]:
    sources = []
    if research.confirmed:
        for candidate in research.candidates:
            if not candidate.model_code:
                continue
            observations = [
                (item, "offer" if item.field == "price_try" else "specification", item.mode)
                for item in candidate.evidence
            ]
            observations.extend(
                (attr, "offer" if attr.key == "seller_offer" else "specification", "live")
                for attr in candidate.attributes if attr.source_id and attr.checked_at and attr.raw_name
            )
            for item, kind, mode in observations:
                if not item.quote or not item.source_url:
                    continue
                try:
                    document = SourceDocument(
                        source_url=item.source_url, model_code=candidate.model_code,
                        kind=kind,
                        mode=mode, checked_at=item.checked_at, text=item.quote,
                    )
                except ValidationError:
                    # Legacy observations can lack an attributable URL or timezone.
                    continue
                sources.append((candidate.id, document))
    return sources
