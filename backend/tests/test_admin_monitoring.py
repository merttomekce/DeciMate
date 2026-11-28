from __future__ import annotations

import json

from fastapi.testclient import TestClient

from decimate_api.config import Settings
from decimate_api.db.models import make_engine, make_session_factory
from decimate_api.llm.sessions import SessionStore
from decimate_api.main import create_app
from decimate_api.research.types import FetchedPage, SearchResult
from decimate_api.services.runs import AppServices
from tests.conftest import Clock


class _SearchStub:
    name = "stub_search"

    def __init__(self, urls: list[str]) -> None:
        self.urls = urls

    async def search(self, query: str, max_results: int = 8) -> list[SearchResult]:
        return [SearchResult(u, f"Result for {query}") for u in self.urls[:max_results]]


class _FetchStub:
    name = "stub_fetch"

    def __init__(self, pages: dict[str, FetchedPage], fail_urls: set[str] | None = None) -> None:
        self.pages = pages
        self.fail_urls = fail_urls or set()

    async def fetch(self, url: str) -> FetchedPage:
        if url in self.fail_urls:
            raise RuntimeError(f"Simulated network crash for {url}")
        return self.pages[url]

    async def close(self) -> None:
        return None


def _page(url: str, name: str, price: float, size: int, clock: Clock) -> FetchedPage:
    ld = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": name,
        "model": name.replace(" ", ""),
        "offers": {"@type": "Offer", "price": price, "priceCurrency": "TRY"},
        "additionalProperty": [{"@type": "PropertyValue", "name": "Screen size", "value": f"{size}\""}],
    }
    return FetchedPage(
        url=url,
        final_url=url,
        ok=True,
        retrieved_at=clock.now,
        title=name,
        text=f"{name}\nScreen size: {size}\"\nPrice: {price} TL",
        html=f"<html><script type='application/ld+json'>{json.dumps(ld)}</script></html>",
        fetcher="stub",
    )


def _admin_app(tmp_path, *, token: str | None = "adm-secret-token", password: str | None = "adm-pass-123", fail_fetch: bool = False):  # noqa: ANN001
    clock = Clock()
    urls = ["https://www.teknosa.com/adm-tv-1"]
    pages = {"https://www.teknosa.com/adm-tv-1": _page(urls[0], "AdminTV 55X", 26000, 55, clock)}
    cfg = Settings(
        database_url=f"sqlite:///{tmp_path / 'adm.db'}",
        qdrant_url=None,
        qdrant_path=None,
        rag_enabled=False,
        target_candidates_min=1,
        max_search_queries=1,
        admin_token=token,
        admin_username="admin",
        admin_password=password,
        _env_file=None,
    )
    engine = make_engine(cfg.database_url)
    svc = AppServices(
        cfg,
        make_session_factory(engine),
        SessionStore(cfg.session_ttl_minutes * 60),
        clock=clock,
        fetcher_factory=lambda: _FetchStub(pages, fail_urls=set(urls) if fail_fetch else set()),
        search_provider=_SearchStub(urls),
    )
    return create_app(cfg, svc)


def test_admin_endpoints_fail_closed_when_unconfigured(tmp_path) -> None:  # noqa: ANN001
    app = _admin_app(tmp_path, token=None, password=None)
    with TestClient(app) as client:
        assert client.get("/api/v1/admin/overview").status_code == 503
        assert client.post("/api/v1/admin/auth/login", json={"token": "anything"}).status_code == 503


def test_admin_auth_workflow_monitoring_and_user_separation(tmp_path) -> None:  # noqa: ANN001
    app = _admin_app(tmp_path)
    with TestClient(app) as user_client, TestClient(app) as admin_client:
        # 1. Regular user runs a research session; cannot touch admin endpoints
        sid = user_client.post("/api/v1/sessions", json={"title": "TV monitoring check"}).json()["id"]
        user_client.post(
            f"/api/v1/sessions/{sid}/messages",
            json={"content": "I need a TV for PS5 and movies, at least 55 inch, max 30,000 TL"},
        )
        assert user_client.post(f"/api/v1/sessions/{sid}/brief/confirm").status_code == 200

        for path in ("/api/v1/admin/overview", "/api/v1/admin/sessions", f"/api/v1/admin/sessions/{sid}"):
            res = user_client.get(path)
            assert res.status_code == 401
            assert res.json()["error"]["code"] == "admin_auth_required"

        # 2. User starts research and reads user-facing SSE + run endpoint
        run_res = user_client.post(f"/api/v1/sessions/{sid}/research", json={"task": "initial_research"})
        assert run_res.status_code == 202
        run_id = run_res.json()["id"]
        assert "agent_errors" not in run_res.json() and "stats" not in run_res.json()

        user_sse_frames: list[str] = []
        with user_client.stream("GET", f"/api/v1/sessions/{sid}/research/stream", params={"run_id": run_id}) as resp:
            assert resp.status_code == 200
            for line in resp.iter_lines():
                if line:
                    user_sse_frames.append(line)
        user_sse = "\n".join(user_sse_frames)
        assert "event: run_started" in user_sse
        assert "event: run_finished" in user_sse
        assert "agent_started" not in user_sse
        assert "technical_specification" not in user_sse

        user_run_detail = user_client.get(f"/api/v1/sessions/{sid}/research/{run_id}").json()
        assert "events" not in user_run_detail
        assert "agent_errors" not in user_run_detail

        user_restore = user_client.get(f"/api/v1/sessions/{sid}/restore").json()
        assert "stats" not in user_restore["latest_run"]
        assert "analysis_mode" not in json.dumps(user_restore["messages"])

        # 3. Admin logs in via password -> gets HttpOnly cookie -> inspects workflow and execution nodes
        bad_login = admin_client.post("/api/v1/admin/auth/login", json={"username": "admin", "password": "wrong"})
        assert bad_login.status_code == 401

        login = admin_client.post("/api/v1/admin/auth/login", json={"username": "admin", "password": "adm-pass-123"})
        assert login.status_code == 200
        assert any("decimate_admin_sid=" in c and "httponly" in c.lower() for c in login.headers.get_list("set-cookie"))
        assert admin_client.get("/api/v1/admin/auth/me").json()["authenticated"] is True

        ov = admin_client.get("/api/v1/admin/overview")
        assert ov.status_code == 200
        assert ov.json()["counts"]["sessions"] >= 1
        assert ov.json()["counts"]["runs_total"] >= 1

        sess_detail = admin_client.get(f"/api/v1/admin/sessions/{sid}").json()
        assert any(e["agent_name"] == "needs_analysis" for e in sess_detail["executions"])
        assert sess_detail["decision_trace"]

        wf = admin_client.get(f"/api/v1/admin/runs/{run_id}/workflow")
        assert wf.status_code == 200
        wf_data = wf.json()
        nodes = {n["step"]: n for n in wf_data["nodes"]}
        assert "coordinator" in nodes and "discover" in nodes and "evaluate" in nodes
        assert nodes["discover"]["status"] == "completed"
        assert nodes["discover"]["sources"]
        assert "chain_of_thought" not in json.dumps(wf_data).lower()

        exec_id = nodes["discover"]["execution_id"]
        ex_detail = admin_client.get(f"/api/v1/admin/runs/{run_id}/executions/{exec_id}")
        assert ex_detail.status_code == 200
        assert ex_detail.json()["agent_name"] == "discovery"

        # 4. Admin SSE stream works with token header too and includes agent_started events
        with TestClient(app) as token_client:
            hdr = {"X-Admin-Token": "adm-secret-token"}
            admin_sse_lines: list[str] = []
            with token_client.stream("GET", f"/api/v1/admin/runs/{run_id}/stream", headers=hdr) as resp:
                assert resp.status_code == 200
                for line in resp.iter_lines():
                    if line:
                        admin_sse_lines.append(line)
            assert "event: agent_started" in "\n".join(admin_sse_lines)

        # 5. Logout revokes admin session
        assert admin_client.post("/api/v1/admin/auth/logout").status_code == 200
        assert admin_client.get("/api/v1/admin/overview").status_code == 401


def test_admin_monitoring_captures_failed_agent_step(tmp_path) -> None:  # noqa: ANN001
    app = _admin_app(tmp_path, fail_fetch=True)
    with TestClient(app) as user_client, TestClient(app) as admin_client:
        sid = user_client.post("/api/v1/sessions", json={"title": "Failure trace"}).json()["id"]
        user_client.post(
            f"/api/v1/sessions/{sid}/messages",
            json={"content": "I need a TV for PS5 and movies, at least 55 inch, max 30,000 TL"},
        )
        user_client.post(f"/api/v1/sessions/{sid}/brief/confirm")
        run_id = user_client.post(f"/api/v1/sessions/{sid}/research", json={"task": "initial_research"}).json()["id"]
        with user_client.stream("GET", f"/api/v1/sessions/{sid}/research/stream", params={"run_id": run_id}) as resp:
            for _ in resp.iter_lines():
                pass

        wf = admin_client.get(
            f"/api/v1/admin/runs/{run_id}/workflow",
            headers={"Authorization": "Bearer adm-secret-token"},
        ).json()
        nodes = {n["step"]: n for n in wf["nodes"]}
        assert nodes["discover"]["status"] == "failed"
        assert "Simulated network crash" in (nodes["discover"]["error"] or "")
