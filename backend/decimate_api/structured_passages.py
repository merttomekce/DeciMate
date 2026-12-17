"""Conservative numeric observations from attributable retrieved passages."""
import re
from hashlib import sha256
from urllib.parse import urlsplit

from .agents.contracts import SpecialistUnavailable
from .evidence_retrieval import EvidenceRetriever
from .research_models import Brief, Candidate, Evidence, EvidenceField

_PRICE = re.compile(r"(?<!\w)(?:₺\s*)?(\d{1,3}(?:[.,]\d{3})+|\d{4,8})\s*(?:TL|TRY|₺)\b", re.I)
_SCREEN = re.compile(r"(?<!\w)(\d{1,3}(?:[.,]\d)?)\s*(?:inç|inches|inch|\")", re.I)


def _number(text: str, field: EvidenceField) -> int | float | None:
    pattern = _PRICE if field == "price_try" else _SCREEN
    values = []
    for match in pattern.finditer(text):
        raw = match.group(1)
        if field == "price_try":
            value = int(raw.replace(".", "").replace(",", ""))
            if not 0 < value <= 100_000_000:
                continue
        else:
            value = float(raw.replace(",", "."))
            if not 0 < value <= 200:
                continue
        values.append(value)
    return values[0] if len(values) == 1 else None


def passage_specialist(retriever: EvidenceRetriever, research_id: str, owner: str,
                       field: EvidenceField):
    kind = "offer" if field == "price_try" else "specification"
    query = "fiyat TL TRY ₺ price" if field == "price_try" else "ekran boyutu inç inch screen size"

    def collect(_brief: Brief, candidates: tuple[Candidate, ...]) -> dict[str, list[Evidence]]:
        observations = {}
        for candidate in candidates:
            if not candidate.model_code:
                continue
            hits = retriever.search(research_id, owner, candidate.model_code, query, 5,
                                    kinds={kind}, candidate_id=candidate.id, latest=True,
                                    include_fixtures=False,
                                    method="semantic" if retriever.semantic else "bm25") or []
            for passage in hits:
                value = _number(passage.text, field)
                if value is None or passage.mode != "live":
                    continue
                identifier = sha256(f"{passage.id}/{field}/{value}".encode()).hexdigest()
                observations.setdefault(candidate.id, []).append(Evidence(
                    id=identifier, field=field, value=value, verification="unverified",
                    source_label=urlsplit(str(passage.source_url)).hostname or "source",
                    source_url=str(passage.source_url), quote=passage.text[:1000],
                    checked_at=passage.checked_at, mode="live", source_id=passage.id,
                ))
        if not observations:
            raise SpecialistUnavailable("No attributable numeric passage matched the requested field.")
        return observations
    return collect
