from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from decimate_api.local_accounts import LocalAccounts
from decimate_api.main import create_app
from decimate_api.model_connection.gateway import ModelGateway

ORIGIN = "http://127.0.0.1:5173"
PASSWORD = "local-admin-test-password"


class AdminTest(TestCase):
    def setUp(self) -> None:
        directory = Path(self.enterContext(TemporaryDirectory()))
        database = directory / "research.sqlite3"
        app = create_app(database)
        self.admin = self.enterContext(TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50000)))
        self.customer = self.enterContext(TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50001)))
        self.accounts = LocalAccounts(database.with_suffix(".accounts.sqlite3"))

    def register(self, client, username: str) -> dict:
        response = client.post("/api/account/register", json={"username": username, "password": PASSWORD})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["account"]

    def test_only_local_admin_can_access_and_manage_accounts(self) -> None:
        accounts_url = "/api/admin/accounts"
        self.assertEqual(self.admin.get(accounts_url).status_code, 403)
        admin = self.register(self.admin, "operator")
        customer = self.register(self.customer, "shopper")
        self.assertFalse(admin["admin"])
        self.assertEqual(self.admin.get(accounts_url).status_code, 403)
        self.assertTrue(self.accounts.set_admin("operator", admin=True))
        self.assertTrue(self.admin.get("/api/account/session").json()["account"]["admin"])
        self.assertEqual(self.admin.get(accounts_url, headers={"Origin": "https://foreign.example"}).status_code, 403)

        path = accounts_url + "/" + customer["id"]
        self.assertEqual(self.customer.patch(path, json={"enabled": False}).status_code, 403)
        available = self.admin.get(accounts_url)
        self.assertEqual(available.headers["cache-control"], "no-store")
        self.assertEqual(available.json()["accounts"][1]["active_sessions"], 1)
        self.assertEqual(self.admin.patch(path, json={"enabled": "false"}).status_code, 422)
        self.assertEqual(self.admin.patch(accounts_url + "/" + admin["id"], json={"enabled": False}).status_code, 409)

        profile = {"mode": "local", "base_url": "http://127.0.0.1:8001/v1", "model": "test-model"}
        with patch.object(ModelGateway, "complete", new_callable=AsyncMock, return_value="OK"):
            connection = self.customer.post("/api/agent-model/session", json=profile)
            self.assertEqual(connection.status_code, 200, connection.text)
        self.assertTrue(self.customer.get("/api/agent-model/session").json()["connected"])

        self.assertEqual(self.admin.patch(path, json={"enabled": False}).json(), {"enabled": False})
        self.assertIsNone(self.customer.get("/api/account/session").json()["account"])
        self.assertFalse(self.customer.get("/api/agent-model/session").json()["connected"])
        login = {"username": "shopper", "password": PASSWORD}
        self.assertEqual(self.customer.post("/api/account/login", json=login).status_code, 401)
        self.assertEqual(self.admin.get(accounts_url).json()["accounts"][1]["active_sessions"], 0)
        self.assertEqual(self.admin.patch(path, json={"enabled": True}).json(), {"enabled": True})
        self.assertIsNone(self.customer.get("/api/account/session").json()["account"])
        self.assertEqual(self.customer.post("/api/account/login", json=login).status_code, 200)
        self.assertFalse(self.customer.get("/api/agent-model/session").json()["connected"])
        self.assertEqual(self.admin.post(path + "/revoke-sessions").json()["revoked"], 1)
        self.assertIsNone(self.customer.get("/api/account/session").json()["account"])
        self.assertTrue(self.admin.get(accounts_url + "?query=SHOP&state=enabled").json()["accounts"][0]["enabled"])

        self.assertTrue(self.accounts.set_admin("operator", admin=False))
        self.assertEqual(self.admin.get(accounts_url).status_code, 403)

    def test_admin_audit_exposes_checks_and_follow_up_metadata_without_private_text(self) -> None:
        self.register(self.customer, "shopper")
        draft = self.customer.post("/api/research", json={
            "request": "Film için en az 50 inç televizyon istiyorum. Private text from customer.",
        }).json()
        self.register(self.admin, "operator")
        self.assertTrue(self.accounts.set_admin("operator", admin=True))
        path = "/api/research/" + draft["id"]
        runs_url = "/api/admin/research"
        audit_url = runs_url + "/" + draft["id"]

        self.assertEqual(self.admin.get(path).status_code, 404)
        self.assertEqual(self.customer.get(runs_url).status_code, 403)
        self.assertEqual(self.customer.get(audit_url).status_code, 403)
        self.assertFalse(self.admin.get(audit_url).json()["confirmed"])
        self.assertEqual(self.admin.get(runs_url + "/unknown").status_code, 404)

        response = self.customer.post(path + "/needs-reply", json={"turn_count": 0, "answer": "35 bin. Private answer."})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.customer.put(path + "/brief", json=response.json()["brief"]).status_code, 200)
        self.assertIn("event: complete", self.customer.post(path + "/run").text)

        runs = self.admin.get(runs_url)
        self.assertEqual(runs.status_code, 200)
        self.assertEqual(runs.json()["runs"][0]["replies"], 1)
        self.assertTrue(runs.json()["runs"][0]["researched"])
        audit = self.admin.get(audit_url)
        self.assertEqual(audit.status_code, 200, audit.text)
        for response in (runs, audit):
            self.assertNotIn("Private", response.text)
            self.assertNotIn("shopper", response.text)
        report = audit.json()
        self.assertTrue(report["confirmed"])
        self.assertEqual(report["follow_ups"], [{"field": "budget", "answered": True}])
        self.assertEqual(report["brief"], {"min_budget_try": None, "budget_try": 35000, "min_screen_inches": 50.0})
        self.assertIsNone(report["test_conversation"])
        products = report["candidates"]
        self.assertTrue(products)
        self.assertEqual(products[0]["name"], "Product 1")
        self.assertGreater(products[0]["verified_count"], 0)
        outcomes = {check["outcome"] for item in products for check in item["checks"]["checks"]}
        self.assertTrue({"pass", "fail"}.issubset(outcomes))
        self.assertIn("research_completed", {step["kind"] for step in report["steps"]})
        events = self.admin.get("/api/admin/activity", params={"area": "research", "target": draft["id"], "outcome": "ok"})
        self.assertEqual(events.status_code, 200, events.text)
        self.assertNotIn("Private", events.text)
        self.assertEqual([event["action"] for event in events.json()["events"]], [
            "Demo product search", "Brief confirmed", "Follow-up recorded", "Demo brief drafted",
        ])
        stats = self.admin.get("/api/admin/overview").json()
        self.assertEqual(stats["completed_runs"], 1)
        self.assertEqual(stats["administrators"], 1)
        self.assertGreater(stats["rejected_24h"], 0)
        self.assertEqual(self.customer.get("/api/admin/activity").status_code, 403)

    def test_first_admin_setup_reserves_username_and_code_can_only_be_used_once(self) -> None:
        code = self.accounts.prepare_admin_setup("operator")
        login = {"username": "operator", "password": PASSWORD}
        self.assertEqual(self.customer.post("/api/account/register", json=login).status_code, 409)
        self.assertEqual(self.customer.post("/api/account/admin-setup", json={**login, "code": "x" * 43}).status_code, 403)
        self.assertEqual(self.admin.post("/api/account/admin-setup", json={**login, "code": code}).status_code, 201)
        self.assertTrue(self.admin.get("/api/account/session").json()["account"]["admin"])
        self.assertEqual(self.customer.post("/api/account/admin-setup", json={**login, "code": code}).status_code, 403)
        self.assertNotIn(code.encode(), self.accounts.path.read_bytes())
        self.assertNotIn(code, self.admin.get("/api/admin/activity").text)
        with self.assertRaises(ValueError):
            self.accounts.prepare_admin_setup("someone-else")

    def test_only_own_test_runs_expose_extraction_and_product_details(self) -> None:
        message = {"request": "Minimum 30k TL for a 50 inch TV. PRIVATE LAB PHRASE", "test": True}
        self.register(self.customer, "shopper")
        self.assertEqual(self.customer.post("/api/research", json=message).status_code, 403)
        self.register(self.admin, "operator")
        self.assertTrue(self.accounts.set_admin("operator", admin=True))
        response = self.admin.post("/api/research", json=message)
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()
        path = "/api/research/" + draft["id"]
        self.assertEqual(self.admin.get("/api/research").json(), [])
        answer = self.admin.post(path + "/needs-reply", json={"turn_count": 0, "answer": "up to 35k TL"})
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual(self.admin.put(path + "/brief", json=answer.json()["brief"]).status_code, 200)
        self.assertIn("event: complete", self.admin.post(path + "/run").text)
        audit_url = "/api/admin/research/" + draft["id"]
        audit = self.admin.get(audit_url)
        self.assertEqual(audit.status_code, 200, audit.text)
        details = audit.json()
        self.assertEqual(details["test_conversation"]["request"], message["request"])
        self.assertEqual(details["test_conversation"]["readings"][0]["applied"]["min_budget_try"], 30_000)
        self.assertEqual(details["candidates"][0]["name"], "Vista 55")
        self.assertTrue(details["candidates"][0]["details"]["evidence"])
        self.assertTrue(self.accounts.set_admin("shopper", admin=True))
        redacted = self.customer.get(audit_url).json()
        self.assertIsNone(redacted["test_conversation"])
        self.assertEqual(redacted["candidates"][0]["name"], "Product 1")
        self.assertIsNone(redacted["candidates"][0]["details"])

    def test_activity_log_records_redacted_http_request_for_model_connected(self) -> None:
        self.register(self.admin, "operator")
        self.register(self.customer, "shopper")
        self.assertTrue(self.accounts.set_admin("operator", admin=True))

        secret_key = "super-secret-mistral-key"
        with patch.object(ModelGateway, "complete", new_callable=AsyncMock, return_value="OK"):
            local_resp = self.customer.post("/api/agent-model/session", json={
                "mode": "local", "base_url": "http://127.0.0.1:8001/v1", "model": "qwen2.5",
            })
            self.assertEqual(local_resp.status_code, 200, local_resp.text)

            cloud_resp = self.customer.post("/api/agent-model/session", json={
                "mode": "cloud", "provider": "mistral", "api_key": secret_key,
            })
            self.assertEqual(cloud_resp.status_code, 200, cloud_resp.text)

            retest_resp = self.customer.post("/api/agent-model/session/test")
            self.assertEqual(retest_resp.status_code, 200, retest_resp.text)

        activity = self.admin.get("/api/admin/activity", params={"area": "model"})
        self.assertEqual(activity.status_code, 200, activity.text)
        self.assertNotIn(secret_key, activity.text)
        self.assertNotIn(secret_key.encode(), self.accounts.path.read_bytes())

        events = activity.json()["events"]
        tested = next(e for e in events if e["action"] == "Model connection tested")
        self.assertEqual(tested["http_request"]["method"], "POST")
        self.assertEqual(tested["http_request"]["url"], "https://api.mistral.ai/v1/chat/completions")
        self.assertEqual(tested["http_request"]["headers"]["Authorization"], "Bearer [REDACTED]")
        self.assertEqual(tested["http_request"]["body"]["model"], "mistral-small-latest")

        connected_events = [e for e in events if e["action"] == "Model connected"]
        self.assertEqual(len(connected_events), 2)
        self.assertEqual(connected_events[0]["http_request"]["url"], "https://api.mistral.ai/v1/chat/completions")
        self.assertEqual(connected_events[1]["http_request"]["url"], "http://127.0.0.1:8001/v1/chat/completions")
        self.assertEqual(connected_events[1]["http_request"]["body"]["model"], "qwen2.5")
