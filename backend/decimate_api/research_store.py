from datetime import datetime
from pathlib import Path

from sqlalchemy import JSON, URL, create_engine, select, update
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


class ResearchStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.engine = create_engine(URL.create("sqlite", database=str(path)))

    def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        Base.metadata.create_all(self.engine)

    def close(self) -> None:
        self.engine.dispose()

    def create(self, research: Research) -> None:
        with Session(self.engine) as session:
            session.add(ResearchRow(
                id=research.id, revision=1, updated_at=now(), snapshot=research.model_dump(mode="json"),
            ))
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

    def save(self, research: Research, revision: int) -> bool:
        with Session(self.engine) as session:
            result = session.execute(
                update(ResearchRow)
                .where(ResearchRow.id == research.id, ResearchRow.revision == revision)
                .values(revision=revision + 1, updated_at=now(), snapshot=research.model_dump(mode="json"))
            )
            session.commit()
            return result.rowcount == 1
