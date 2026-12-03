from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fastapi.testclient import TestClient

from decimate_api.main import create_app


class HealthTest(TestCase):
    def test_health_endpoint_reports_available_api(self) -> None:
        with TemporaryDirectory() as tmp, TestClient(create_app(Path(tmp) / "health.db")) as client:
            response = client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
