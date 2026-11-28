from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient

from decimate_api.config import Settings
from decimate_api.db.models import make_engine, make_session_factory
from decimate_api.llm.sessions import SessionStore
from decimate_api.main import create_app
from decimate_api.services.context import Ctx
from decimate_api.services.read_models import map_consistency_errors
from decimate_api.services.runs import AppServices
from tests.conftest import Clock


def _make_app(db_path: str, clock: Clock):
    cfg = Settings(
        database_url=f"sqlite:///{db_path}",
        qdrant_url=None,
        qdrant_path=None,
        rag_enabled=False,
        price_freshness_hours=24,
        _env_file=None,
    )
    engine = make_engine(cfg.database_url)
    factory = make_session_factory(engine)
    svc = AppServices(cfg, factory, SessionStore(cfg.session_ttl_minutes * 60), clock=clock)
    return create_app(cfg, svc), svc, factory


def test_full_rest_workflow_selective_reopen_stale_prices_and_restore(tmp_path) -> None:  # noqa: ANN001
    db_file = str(tmp_path / "decimate.db")
    clock = Clock()
    app1, _, factory1 = _make_app(db_file, clock)

    with TestClient(app1) as client:
        # OpenAPI documentation is generated and lists the v1 routes
        schema = client.get("/openapi.json")
        assert schema.status_code == 200
        paths = schema.json()["paths"]
        assert "/api/v1/sessions" in paths
        assert "/api/v1/sessions/{session_id}/decision-map" in paths
        assert "/api/v1/sessions/{session_id}/research/stream" in paths

        # 1. Create session + natural language message
        s_res = client.post("/api/v1/sessions", json={"title": "Living room TV"})
        assert s_res.status_code == 201
        sid = s_res.json()["id"]

        msg1 = client.post(
            f"/api/v1/sessions/{sid}/messages",
            json={"content": "I need a TV for PS5 and movies. My maximum budget is 30,000 TL."},
        )
        assert msg1.status_code == 200
        data1 = msg1.json()
        assert data1["brief"]["category"] == "tv"
        assert data1["brief"]["budget"]["max"] == 30000
        q_slots = [q["key"] for q in data1["questions"]]
        assert "budget" not in q_slots and "usage" not in q_slots
        assert q_slots[0] == "min_screen_size"

        # 2. Answer follow-up question ("at least 55 inch") -> brief updated, gate enforced before confirmation
        msg2 = client.post(f"/api/v1/sessions/{sid}/messages", json={"content": "at least 55 inch"})
        assert msg2.status_code == 200
        brief2 = msg2.json()["brief"]
        assert any(r["attribute"] == "screen_size_in" and r["value"] == 55 for r in brief2["hard_constraints"])
        assert not brief2["confirmed"]

        blocked_cand = client.post(f"/api/v1/sessions/{sid}/candidates", json={"name": "Early TV"})
        assert blocked_cand.status_code == 409
        assert blocked_cand.json()["error"]["code"] == "brief_not_confirmed"

        blocked_research = client.post(f"/api/v1/sessions/{sid}/research", json={"task": "initial_research"})
        assert blocked_research.status_code == 409
        assert blocked_research.json()["error"]["code"] == "brief_not_confirmed"

        # 3. Confirm brief
        conf = client.post(f"/api/v1/sessions/{sid}/brief/confirm")
        assert conf.status_code == 200
        assert conf.json()["confirmed"] is True

        # 4. Add candidates and evidence
        def add_cand(name: str, *, size: float | None = None, price: float | None = None, hdmi: bool | None = None):
            c = client.post(f"/api/v1/sessions/{sid}/candidates", json={"name": name})
            assert c.status_code == 201
            cid = c.json()["id"]
            if size is not None:
                res = client.post(
                    f"/api/v1/sessions/{sid}/candidates/{cid}/evidence",
                    json={
                        "kind": "spec",
                        "key": "screen_size_in",
                        "value": size,
                        "source_type": "manufacturer",
                        "source_url": f"https://maker.example/{cid}",
                        "passage": f"Screen size: {size} inch",
                    },
                )
                assert res.status_code == 201
            if price is not None:
                res = client.post(
                    f"/api/v1/sessions/{sid}/candidates/{cid}/evidence",
                    json={
                        "kind": "offer",
                        "key": "price_try",
                        "value": price,
                        "source_type": "retailer",
                        "source_url": f"https://shop.example/{cid}",
                        "passage": f"Price: {price} TL",
                    },
                )
                assert res.status_code == 201
            if hdmi is not None:
                res = client.post(
                    f"/api/v1/sessions/{sid}/candidates/{cid}/evidence",
                    json={
                        "kind": "spec",
                        "key": "hdmi_2_1",
                        "value": hdmi,
                        "source_type": "manufacturer",
                        "source_url": f"https://maker.example/{cid}",
                        "passage": f"HDMI 2.1: {hdmi}",
                    },
                )
                assert res.status_code == 201
            return cid

        c_over_budget = add_cand("Pricey OLED 65", size=65, price=35000, hdmi=True)
        c_too_small = add_cand("Compact TV 50", size=50, price=22000, hdmi=True)
        c_pending = add_cand("Mystery TV 55", size=55)  # missing price -> pending
        c_pref_miss = add_cand("Value LED 55", size=55, price=27000, hdmi=False)  # preference miss -> still active

        cands = {c["id"]: c for c in client.get(f"/api/v1/sessions/{sid}/candidates").json()}
        assert cands[c_over_budget]["state"] == "eliminated"
        assert cands[c_too_small]["state"] == "eliminated"
        assert cands[c_pending]["state"] == "pending"
        assert cands[c_pref_miss]["state"] == "active"

        # 5. Shortlist, user-eliminate on preference, and reverse preserving history
        sl = client.post(
            f"/api/v1/sessions/{sid}/candidates/{c_pref_miss}/decisions",
            json={"action": "shortlist", "reason": "Great price"},
        )
        assert sl.status_code == 200
        assert sl.json()["candidate"]["state"] == "shortlisted"

        hdmi_req = next(r["id"] for r in brief2["preferences"] if r["attribute"] == "hdmi_2_1")
        elim = client.post(
            f"/api/v1/sessions/{sid}/candidates/{c_pref_miss}/decisions",
            json={"action": "eliminate", "reason": "Want HDMI 2.1 for PS5", "requirement_ids": [hdmi_req]},
        )
        assert elim.status_code == 200
        assert elim.json()["candidate"]["state"] == "eliminated"
        elim_event_id = elim.json()["events"][0]["id"]

        rev = client.post(
            f"/api/v1/sessions/{sid}/decisions/{elim_event_id}/reverse",
            json={"reason": "60 Hz is acceptable after all"},
        )
        assert rev.status_code == 200
        assert rev.json()["candidate"]["state"] == "shortlisted"

        # 6. Selective reopening when budget increases 30,000 -> 40,000
        budget_req = brief2["budget"]["requirement_id"]
        upd = client.patch(f"/api/v1/sessions/{sid}/requirements/{budget_req}", json={"value": 40000})
        assert upd.status_code == 200

        cands_after = {c["id"]: c for c in client.get(f"/api/v1/sessions/{sid}/candidates").json()}
        assert cands_after[c_over_budget]["state"] == "active"
        assert cands_after[c_too_small]["state"] == "eliminated"  # unrelated requirement still violated

        # 7. Decision map consistency against DB
        dm = client.get(f"/api/v1/sessions/{sid}/decision-map")
        assert dm.status_code == 200
        map_json = dm.json()
        map_cands = {n["data"]["candidate_id"]: n["state"] for n in map_json["nodes"] if n["type"] == "candidate"}
        assert map_cands == {cid: c["state"] for cid, c in cands_after.items()}
        with factory1() as db:
            ctx = Ctx(db, Settings(database_url=f"sqlite:///{db_file}", _env_file=None), clock)
            assert map_consistency_errors(ctx, ctx.research(sid)) == []

        # 8. Historical vs refreshed prices
        clock.advance(hours=30)
        ev_list = client.get(f"/api/v1/sessions/{sid}/evidence", params={"candidate_id": c_over_budget, "key": "price_try"}).json()
        assert ev_list[0]["freshness"] == "historical" and ev_list[0]["stale"] is True

        restored_stale = client.get(f"/api/v1/sessions/{sid}/restore").json()
        assert c_over_budget in restored_stale["needs_price_refresh"]
        assert "historical" in restored_stale["notice"].lower()

        refresh_res = client.post(
            f"/api/v1/sessions/{sid}/candidates/{c_over_budget}/evidence",
            json={
                "kind": "offer",
                "key": "price_try",
                "value": 36500,
                "source_type": "retailer",
                "source_url": f"https://shop.example/{c_over_budget}",
                "passage": "Price: 36500 TL",
            },
        )
        assert refresh_res.status_code == 201
        ev_list2 = client.get(f"/api/v1/sessions/{sid}/evidence", params={"candidate_id": c_over_budget, "key": "price_try"}).json()
        assert len(ev_list2) == 2
        assert {e["freshness"] for e in ev_list2} == {"current", "historical"}

        owner_cookie = client.cookies.get("decimate_owner")
        assert owner_cookie

    # 9. Restore state in a brand-new app instance (simulating server restart / new browser session)
    app2, _, _ = _make_app(db_file, clock)
    with TestClient(app2) as client2:
        client2.cookies.set("decimate_owner", owner_cookie)
        sessions = client2.get("/api/v1/sessions").json()
        assert len(sessions) == 1 and sessions[0]["id"] == sid

        snap = client2.get(f"/api/v1/sessions/{sid}/restore")
        assert snap.status_code == 200
        body = snap.json()
        assert body["brief"]["confirmed"] is True
        assert body["brief"]["budget"]["max"] == 40000
        restored_states = {c["id"]: c["state"] for c in body["candidates"]}
        assert restored_states[c_over_budget] == "active"
        assert restored_states[c_too_small] == "eliminated"
        assert restored_states[c_pref_miss] == "shortlisted"
        assert any(e["kind"] == "reversal" for e in body["decision_history"])
        assert len(body["messages"]) == 4
        assert body["decision_map"]["nodes"]
        assert "results_grouped" in body
        grouped_pending = {c["id"]: c for c in body["results_grouped"]["pending"]}
        assert c_pending in grouped_pending
        pending_info = grouped_pending[c_pending]["pending_details"]
        assert pending_info is not None
        assert pending_info["can_resolve_via_research"] is True
        assert any(u["attribute"] == "price_try" and u["issue_type"] == "unknown" for u in pending_info["unresolved_requirements"])

        # 10. Manual exclusion of pending product works with an optional (empty) reason
        excl = client2.post(
            f"/api/v1/sessions/{sid}/candidates/{c_pending}/decisions",
            json={"action": "eliminate", "reason": ""},
        )
        assert excl.status_code == 200
        assert excl.json()["candidate"]["state"] == "eliminated"

        # 11. Early readiness when initial input already covers critical requirements
        s2 = client2.post("/api/v1/sessions", json={"title": "Complete request"}).json()["id"]
        early = client2.post(
            f"/api/v1/sessions/{s2}/messages",
            json={"content": "I need a TV for PS5 and movies, at least 55 inch, max 30,000 TL"},
        )
        assert early.status_code == 200
        assert early.json()["ready_to_confirm"] is True
        assert early.json()["questions"] == []
