"""Opt-in HTTP integration tests against an isolated PostgreSQL instance."""

import json
import os
import socket
import subprocess
import sys
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ProviderHttpFixture:
    @classmethod
    def setUpClass(cls):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            cls.port = sock.getsockname()[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        env = os.environ.copy()
        env.update({
            "ENVIRONMENT": "development",
            "PUBLIC_ORIGIN": cls.base,
            "BOOTSTRAP_DEV_USERS": "true",
            "DEV_SKIP_MFA": "true",
            "DEV_USER_EMAIL": "llm-user@example.com",
            "DEV_USER_PASSWORD": "test-password-user",
            "DEV_ADMIN_EMAIL": "llm-admin@example.com",
            "DEV_ADMIN_PASSWORD": "test-password-admin",
        })
        cls.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(cls.port)],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(100):
            if cls.process.poll() is not None:
                raise RuntimeError("Test API exited during startup")
            try:
                with urlopen(cls.base + "/api/health", timeout=1):
                    return
            except (URLError, TimeoutError):
                time.sleep(0.1)
        cls.process.terminate()
        cls.process.wait(timeout=10)
        raise RuntimeError("Test API did not become ready")

    @classmethod
    def tearDownClass(cls):
        cls.process.terminate()
        cls.process.wait(timeout=10)

    def call(self, path, method="GET", body=None, token=None, origin=True):
        headers = {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if origin:
            headers["Origin"] = self.base
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request(
            self.base + path, method=method, headers=headers,
            data=json.dumps(body).encode() if body is not None else None,
        )
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, response.read()
        except HTTPError as exc:
            return exc.code, exc.read()

@unittest.skipUnless(os.getenv("LLM_TEST_DATABASE") == "1", "requires isolated PostgreSQL")
class ProviderHttpTests(ProviderHttpFixture, unittest.TestCase):
    def test_authorization_and_provider_isolation(self):
        status, _ = self.call("/api/llm/providers")
        self.assertEqual(status, 401)
        status, _ = self.call("/api/llm/providers/openai", "PUT", {"models": ["example"], "api_key": "fake-key"}, origin=False)
        self.assertEqual(status, 403)

        def login(email, password):
            status, body = self.call("/api/auth/login", "POST", {"email": email, "password": password})
            self.assertEqual(status, 200)
            return json.loads(body)["access_token"]

        user = login("llm-user@example.com", "test-password-user")
        admin = login("llm-admin@example.com", "test-password-admin")
        status, body = self.call(
            "/api/llm/providers/openai", "PUT",
            {"api_key": "fake-provider-key", "models": ["example-model"]}, user,
        )
        self.assertEqual(status, 200)
        self.assertNotIn(b"fake-provider-key", body)
        status, body = self.call("/api/llm/providers", token=user)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["providers"][0]["models"], ["example-model"])
        self.assertNotIn(b"fake-provider-key", body)
        status, body = self.call("/api/llm/providers", token=admin)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["providers"], [])
        status, _ = self.call(
            "/api/llm/generate", "POST",
            {"provider": "openai", "model": "example-model", "messages": [{"role": "user", "content": "hello"}]},
            admin,
        )
        self.assertEqual(status, 400)
        status, _ = self.call("/api/llm/providers/openai", "DELETE", token=user)
        self.assertEqual(status, 204)


if __name__ == "__main__":
    unittest.main()
