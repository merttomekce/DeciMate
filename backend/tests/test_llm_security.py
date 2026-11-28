from __future__ import annotations

import logging

from fastapi.testclient import TestClient

from decimate_api.config import Settings
from decimate_api.db.models import make_engine, make_session_factory
from decimate_api.llm.base import LLMError
from decimate_api.llm.redact import redact
from decimate_api.llm.sessions import LLMConfig, SessionStore
from decimate_api.main import create_app
from decimate_api.services.runs import AppServices


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class ProbeClient:
    def __init__(self, config: LLMConfig, fail: bool = False) -> None:
        self.config = config
        self.fail = fail

    async def complete_text(self, system: str, user: str, temperature: float = 0.2) -> str:
        return "ok"

    async def complete_json(self, system: str, user: str, schema, temperature: float = 0.0):  # noqa: ANN001, ANN201
        if self.fail:
            raise LLMError(f"upstream rejected key {self.config.api_key}")
        return schema.model_validate({"ok": True})


def _make_security_app(db_file: str, *, allow_private: bool = True, mono: FakeClock | None = None, fail_probe: bool = False):
    cfg = Settings(
        database_url=f"sqlite:///{db_file}",
        qdrant_url=None,
        qdrant_path=None,
        rag_enabled=False,
        allow_private_llm_endpoints=allow_private,
        session_ttl_minutes=5,
        _env_file=None,
    )
    engine = make_engine(cfg.database_url)
    factory = make_session_factory(engine)
    store = SessionStore(cfg.session_ttl_minutes * 60, clock=mono or FakeClock())
    svc = AppServices(
        cfg,
        factory,
        store,
        llm_client_factory=lambda c: ProbeClient(c, fail=fail_probe),
    )
    return create_app(cfg, svc), svc


def test_api_key_session_only_not_persisted_and_redacted_from_logs(tmp_path, caplog) -> None:  # noqa: ANN001
    db_path = tmp_path / "sec.db"
    secret = "sk-test-secret-key-987654321"
    mono = FakeClock()
    app, svc = _make_security_app(str(db_path), mono=mono, fail_probe=True)

    logger = logging.getLogger("decimate_api.test_security")
    logger.setLevel(logging.INFO)

    with caplog.at_level(logging.INFO):
        with TestClient(app) as client:
            res = client.put(
                "/api/v1/llm",
                json={"mode": "cloud", "provider": "openai", "model": "gpt-4o-mini", "api_key": secret},
            )
            assert res.status_code == 200
            body = res.json()
            assert body["connected"] is True
            assert body["has_api_key"] is True
            assert secret not in res.text

            # HttpOnly + SameSite cookie set for session
            set_cookies = res.headers.get_list("set-cookie")
            assert any("decimate_sid=" in c and "httponly" in c.lower() and "samesite=lax" in c.lower() for c in set_cookies)

            # GET status never leaks the secret
            status = client.get("/api/v1/llm")
            assert status.status_code == 200
            assert secret not in status.text
            assert status.json()["has_api_key"] is True

            # Failed probe redacts the key from error response
            probe_res = client.post("/api/v1/llm/test")
            assert probe_res.status_code == 200
            assert probe_res.json()["reachable"] is False
            assert secret not in probe_res.text
            assert "[REDACTED]" in probe_res.json()["error"]

            # Log filter redacts the secret on root handlers
            logger.error("Authorization failure using %s", secret)
            assert secret not in caplog.text
            assert "[REDACTED]" in caplog.text
            assert secret not in redact(f"bearer {secret}")

            # Create a session & message while key is active, then verify SQLite file has zero occurrences
            s = client.post("/api/v1/sessions", json={"title": "Security check"}).json()
            client.post(f"/api/v1/sessions/{s['id']}/messages", json={"content": "TV under 30000 TL"})

            # Disconnect removes key immediately
            disc = client.delete("/api/v1/llm")
            assert disc.status_code == 200
            assert disc.json()["connected"] is False

            # Reconnect and verify server-side TTL expiry revokes credentials
            client.put(
                "/api/v1/llm",
                json={"mode": "cloud", "provider": "openai", "model": "gpt-4o-mini", "api_key": secret},
            )
            assert client.get("/api/v1/llm").json()["connected"] is True
            mono.advance(seconds=svc.sessions.ttl + 10)
            assert client.get("/api/v1/llm").json()["connected"] is False

        db_bytes = db_path.read_bytes()
        assert secret.encode() not in db_bytes


def test_local_endpoint_configuration_and_private_host_policy(tmp_path) -> None:  # noqa: ANN001
    app_open, _ = _make_security_app(str(tmp_path / "open.db"), allow_private=True)
    with TestClient(app_open) as client:
        res = client.put(
            "/api/v1/llm",
            json={"mode": "local", "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:14b"},
        )
        assert res.status_code == 200
        assert res.json()["mode"] == "local"
        assert res.json()["warnings"]  # unknown capabilities warning for custom local model
        t = client.post("/api/v1/llm/test")
        assert t.status_code == 200 and t.json()["reachable"] is True and t.json()["json_output_works"] is True

    app_strict, _ = _make_security_app(str(tmp_path / "strict.db"), allow_private=False)
    with TestClient(app_strict) as client:
        res = client.put(
            "/api/v1/llm",
            json={"mode": "local", "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:14b"},
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "private_address_blocked"


def test_mistral_ai_provider_listed_and_session_configured(tmp_path) -> None:  # noqa: ANN001
    db_path = tmp_path / "mistral.db"
    mistral_secret = "mistral-test-secret-xyz987"
    app, svc = _make_security_app(str(db_path))

    with TestClient(app) as client:
        providers = client.get("/api/v1/llm/providers").json()["cloud"]
        mistral = next((p for p in providers if p["id"] == "mistral"), None)
        assert mistral is not None
        assert mistral["name"] == "Mistral AI"
        assert mistral["example_model"] == "mistral-small-latest"

        res = client.put(
            "/api/v1/llm",
            json={
                "mode": "cloud",
                "provider": "mistral",
                "model": "mistral-small-latest",
                "api_key": mistral_secret,
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["connected"] is True
        assert body["provider"] == "mistral"
        assert body["model"] == "mistral-small-latest"
        assert body["has_api_key"] is True
        assert mistral_secret not in res.text

        # Internal LiteLLM model prefix is mistral/mistral-small-latest
        sid_cookie = client.cookies.get("decimate_sid")
        sess = svc.sessions.get(sid_cookie)
        assert sess is not None and sess.handle is not None
        assert sess.handle.config.litellm_model == "mistral/mistral-small-latest"

    assert mistral_secret.encode() not in db_path.read_bytes()
