from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class SearchResult:
    url: str
    title: str = ""
    snippet: str = ""
    provider: str = ""


@dataclass
class FetchedPage:
    url: str
    final_url: str
    ok: bool
    retrieved_at: datetime
    title: str = ""
    text: str = ""  # markdown / plain text
    html: str = ""
    status_code: int | None = None
    error: str | None = None
    fetcher: str = ""
    meta: dict = field(default_factory=dict)
