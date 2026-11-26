from unittest import TestCase

from fastapi.testclient import TestClient

from decimate_api.main import app


class HealthTest(TestCase):
    def test_health_endpoint_reports_available_api(self) -> None:
        with TestClient(app) as client:
            response = client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
