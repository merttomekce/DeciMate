"""Interactive Gemini smoke test using synthetic source text and a temporary database."""
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from decimate_api.main import create_app
from decimate_api.research_models import Brief, Candidate, Research, SourceDocument, now
from decimate_api.research_store import ResearchStore


def main() -> None:
    preference = "Gece film izlerken karanlık sahnelerde detay görmek istiyorum."
    quote = "Karanlık sahnelerde ayrıntılar belirgin."
    with TemporaryDirectory() as temp:
        db = Path(temp) / "research.sqlite3"
        with TestClient(create_app(db), base_url="http://127.0.0.1:8000") as api:
            state = Research(request=preference, mode="model", confirmed=True, researched=True,
                             brief=Brief(category="television", preferences=[preference]),
                             candidates=[Candidate(id="tv", name="Test TV", model_code="TEST-55", note="", evidence=[])])
            source = SourceDocument(source_url="https://example.invalid/test-tv#review-1", model_code="TEST-55",
                                    mode="manual", kind="review", checked_at=now(), text=quote)
            store = ResearchStore(db)
            try:
                store.create(state)
                if not store.save(state, 1, sources=[("tv", source)]):
                    raise RuntimeError("Could not prepare the review.")
                passage, = store.list_passages(state.id, "", "TEST-55")
            finally:
                store.close()

            response = api.post("/api/agent-model/session", json={
                "mode": "cloud", "provider": "gemini", "api_key": getpass("Gemini API key: "),
            })
            if response.status_code != 200:
                raise SystemExit(response.json()["detail"])
            result = api.post(f"/api/agent-model/research/{state.id}/analysis")
            result.raise_for_status()
            findings = result.json()["report"]["advice"]["preference_findings"]
            if not any(f["passage_id"] == passage.id and f["source_url"] == str(source.source_url)
                       and f["summary"] in quote for f in findings):
                raise SystemExit("No grounded Gemini finding for the test preference.")
            print("Gemini returned a finding linked to the expected SQLite passage.")


if __name__ == "__main__":
    main()
