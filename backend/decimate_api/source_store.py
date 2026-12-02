import json
import re
from hashlib import sha256

from sqlalchemy import Column, ForeignKey, ForeignKeyConstraint, Index, Integer, MetaData, String, Table, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from .research_models import Research, SourceDocument, SourcePassage


def source_tables(metadata: MetaData) -> tuple[Table, Table]:
    documents = Table(
        "source_document", metadata,
        Column("id", String, primary_key=True),
        Column("research_id", String, nullable=False),
        Column("candidate_id", String, nullable=False),
        Column("model_code", String, nullable=False),
        Column("source_url", String, nullable=False),
        Column("checked_at", String, nullable=False),
        Column("kind", String, nullable=False),
        Column("mode", String, nullable=False),
        Column("text", String, nullable=False),
        ForeignKeyConstraint(
            ["research_id", "candidate_id"],
            ["research_candidate.research_id", "research_candidate.candidate_id"],
        ),
        Index("ix_source_document_model", "research_id", "model_code"),
    )
    passages = Table(
        "source_passage", metadata,
        Column("id", String, primary_key=True),
        Column("document_id", ForeignKey(documents.c.id), nullable=False, index=True),
        Column("position", Integer, nullable=False),
        Column("text", String, nullable=False),
    )
    return documents, passages


def record_documents(session: Session, research: Research, sources: list[tuple[str, SourceDocument]],
                     documents: Table, passages: Table) -> None:
    models = {candidate.id: candidate.model_code for candidate in research.candidates}
    for candidate_id, source in sources:
        if not research.confirmed or models.get(candidate_id) != source.model_code:
            raise ValueError("Source requires a confirmed brief and an exact candidate model match.")
        row = source.model_dump(mode="json")
        row.update(research_id=research.id, candidate_id=candidate_id)
        document_id = sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        session.execute(insert(documents).values(id=document_id, **row).on_conflict_do_nothing())
        paragraphs = re.split(r"\r?\n[ \t]*\r?\n", source.text)
        for position, paragraph in enumerate(filter(str.strip, paragraphs), start=1):
            session.execute(insert(passages).values(
                id=f"{document_id}-{position}", document_id=document_id,
                position=position, text=paragraph.strip(),
            ).on_conflict_do_nothing())


def read_passages(session: Session, research_id: str, model_code: str,
                  documents: Table, passages: Table) -> list[SourcePassage]:
    statement = select(
        passages, documents.c.model_code, documents.c.source_url, documents.c.checked_at,
        documents.c.candidate_id, documents.c.mode, documents.c.kind,
    ).join_from(passages, documents).where(
        documents.c.research_id == research_id, documents.c.model_code == model_code,
    ).order_by(documents.c.id, passages.c.position)
    return [SourcePassage.model_validate(row) for row in session.execute(statement).mappings()]
