import unittest
from fastapi.testclient import TestClient

from app.main import app
from app.security import decrypt_secret, encrypt_secret


class PhaseOneSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_context = TestClient(app)
        cls.client = cls.client_context.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client_context.__exit__(None, None, None)

    def test_health_endpoint(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_admin_login_returns_bearer_token(self):
        response = self.client.post("/api/auth/login", json={"password": "phase-one-test-password"})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["access_token"])
        self.assertEqual(payload["token_type"], "bearer")
        self.assertEqual(payload["expires_in"], 43200)

    def test_invalid_login_is_rejected(self):
        response = self.client.post("/api/auth/login", json={"password": "wrong-password"})
        self.assertEqual(response.status_code, 401)

    def test_secret_encryption_round_trip(self):
        original = "test-github-token-do-not-use"
        self.assertEqual(decrypt_secret(encrypt_secret(original)), original)


if __name__ == "__main__":
    unittest.main()
