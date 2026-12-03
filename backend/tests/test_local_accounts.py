from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from decimate_api.main import create_app
from decimate_api.model_connection.gateway import ModelGateway

ORIGIN = "http://127.0.0.1:5173"
PASSWORD = "local-test-password-only"
PROFILE = {"mode": "local", "base_url": "http://127.0.0.1:8001/v1", "model": "test-model"}


class LocalAccountsTest(TestCase):
    def setUp(self) -> None:
        self.database = Path(self.enterContext(TemporaryDirectory())) / "decimate.sqlite3"
        self.client = self.enterContext(self.open_client(create_app(self.database)))

    def open_client(self, app):
        return TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50000))

    def register(self, username: str):
        response = self.client.post("/api/account/register", json={"username": username, "password": PASSWORD})
        self.assertEqual(response.status_code, 201, response.text)
        return response

    def test_local_accounts_isolate_research_profiles_and_connections(self) -> None:
        self.assertEqual(self.client.get("/api/agent-model/profiles").status_code, 401)
        self.register("mert")
        result = self.client.post("/api/research", json={"request": "A TV under 30,000 TL."})
        self.assertEqual(result.status_code, 201, result.text)
        research = result.json()
        path = "/api/research/" + research["id"]
        self.assertEqual(self.client.post("/api/agent-model/profiles", json=PROFILE).status_code, 201)
        with patch.object(ModelGateway, "complete", new_callable=AsyncMock, side_effect=[
            "OK", '{"brief":{"category":"television","budget_try":30000}}',
        ]):
            self.assertEqual(self.client.post("/api/agent-model/session", json={**PROFILE, "api_key": "dummy-secret"}).status_code, 200)
            draft = self.client.post("/api/agent-model/research", json={"request": "A TV for movies."})
            self.assertEqual(draft.status_code, 201, draft.text)
        model_path = "/api/research/" + draft.json()["id"]
        self.assertEqual(self.client.get(model_path).json()["mode"], "model")
        model_cookie = self.client.cookies.get("decimate_model_session")
        self.assertEqual(self.client.post("/api/account/logout").status_code, 200)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get(model_path).status_code, 404)
        self.register("melih")
        for route in ("passages", "passages/search", "review-summary", "evidence/offer-1"):
            with self.subTest(route=route):
                self.assertEqual(self.client.get(f"{path}/{route}", params={"model_code": "VISTA-55", "q": "x"}).status_code, 404)
        self.assertEqual(self.client.get("/api/research").json(), [])
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.put(path + "/brief", json=research["brief"]).status_code, 404)
        self.assertEqual(self.client.get("/api/agent-model/research/" + research["id"] + "/analysis").status_code, 404)
        self.assertEqual(self.client.get("/api/agent-model/profiles").json(), [])
        self.assertFalse(self.client.get("/api/agent-model/session", headers={
            "Cookie": f"decimate_account={self.client.cookies.get('decimate_account')}; decimate_model_session={model_cookie}",
        }).json()["connected"])
        self.assertEqual(self.client.post("/api/account/login", json={"username": "MERT", "password": PASSWORD}).status_code, 200)
        self.assertEqual(self.client.get(path).json(), research)
        self.assertEqual(self.client.get("/api/agent-model/profiles").json()[0]["model"], PROFILE["model"])
        self.assertFalse(self.client.get("/api/agent-model/session").json()["connected"])

    def test_sign_in_and_session_survive_restart_without_plaintext_password(self) -> None:
        registered = self.register("tester")
        cookie = self.client.cookies.get("decimate_account")
        self.assertTrue(cookie)
        self.assertIn("httponly", registered.headers["set-cookie"].lower())
        self.assertIn("samesite=strict", registered.headers["set-cookie"].lower())
        self.assertEqual(self.client.post("/api/account/register", json={
            "username": "Tester", "password": PASSWORD,
        }).status_code, 409)
        self.assertEqual(self.client.post("/api/account/login", json={
            "username": "tester", "password": "wrong-test-password",
        }).status_code, 401)
        self.assertEqual(self.client.post("/api/account/logout", headers={"Origin": "https://other.example"}).status_code, 403)
        with self.open_client(create_app(self.database)) as restarted:
            restarted.cookies.set("decimate_account", cookie)
            self.assertEqual(restarted.get("/api/account/session").json()["account"]["username"], "tester")
            self.assertEqual(restarted.post("/api/account/logout").status_code, 200)
            restarted.cookies.set("decimate_account", cookie)
            self.assertIsNone(restarted.get("/api/account/session").json()["account"])
        for file in self.database.parent.glob("*.sqlite3"):
            self.assertNotIn(PASSWORD.encode(), file.read_bytes())
            self.assertNotIn(cookie.encode(), file.read_bytes())

    def test_existing_guest_research_schema_remains_readable(self) -> None:
        old_path = self.database.with_name("old.sqlite3")
        with closing(sqlite3.connect(old_path)) as db, db:
            db.execute("CREATE TABLE research (id TEXT PRIMARY KEY, revision INTEGER, updated_at DATETIME, snapshot JSON)")
            db.execute("INSERT INTO research VALUES ('legacy', 1, CURRENT_TIMESTAMP, ?)", (
                '{"id":"legacy","request":"Existing guest research","brief":{"category":"television"}}',
            ))
        with self.open_client(create_app(old_path)) as migrated:
            self.assertEqual(migrated.get("/api/research").json()[0]["id"], "legacy")
            self.assertEqual(migrated.post("/api/account/register", json={
                "username": "tester", "password": PASSWORD,
            }).status_code, 201)
            self.assertEqual(migrated.get("/api/research").json(), [])
