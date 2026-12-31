"""Persistent chat HTTP integration against disposable PostgreSQL with a mocked model."""

import json
import os
import socket
import subprocess
import sys
import time
import unittest
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from test_llm_http import ProviderHttpFixture


@unittest.skipUnless(os.getenv("LLM_TEST_DATABASE") == "1", "requires isolated PostgreSQL")
class PersistedChatHttpTests(ProviderHttpFixture, unittest.TestCase):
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
        bootstrap = (
            "import uvicorn; from app.api.routes import runs; "
            "runs.generate_response = lambda body, request, user: {'text': 'Mock reply'}; "
            f"uvicorn.run('app.main:app', host='127.0.0.1', port={cls.port})"
        )
        cls.process = subprocess.Popen(
            [sys.executable, "-c", bootstrap],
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

    def test_successful_turn_restore_and_owner_isolation(self):
        def login(email, password):
            status, body = self.call("/api/auth/login", "POST", {"email": email, "password": password})
            self.assertEqual(status, 200)
            return json.loads(body)["access_token"]

        user = login("llm-user@example.com", "test-password-user")
        admin = login("llm-admin@example.com", "test-password-admin")
        status, body = self.call("/api/chat/threads", "POST", {"title": "Test chat"}, user)
        self.assertEqual(status, 201)
        thread = json.loads(body)
        path = "/api/chat/threads/" + thread["id"]
        turn = {
            "run_id": str(uuid4()),
            "message_id": str(uuid4()),
            "revision": thread["revision"],
            "provider": "openai",
            "model": "mock-model",
            "content": "Hello",
        }
        status, body = self.call(path + "/turns", "POST", turn, user)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["run"]["status"], "completed")
        self.assertEqual(json.loads(body)["revision"], 2)

        status, body = self.call(path + "/turns", "POST", turn, user)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["revision"], 2)

        self.assertEqual(self.call(path + "/messages", token=admin)[0], 404)
        self.assertEqual(self.call(path + "/runs/" + turn["run_id"], token=admin)[0], 404)
        new_session = login("llm-user@example.com", "test-password-user")
        status, body = self.call(path + "/messages?after=-1&limit=100", token=new_session)
        self.assertEqual(status, 200)
        self.assertEqual(
            [(message["role"], message["content"]) for message in json.loads(body)["messages"]],
            [("user", "Hello"), ("assistant", "Mock reply")],
        )
        run_path = path + "/runs/" + turn["run_id"]
        self.assertEqual(self.call(run_path + "/cancel", "POST")[0], 401)
        self.assertEqual(self.call(run_path + "/cancel", "POST", token=admin)[0], 404)
        self.assertEqual(self.call(run_path + "/cancel", "POST", token=user, origin=False)[0], 403)
        status, body = self.call(run_path + "/cancel", "POST", token=user)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["run"]["status"], "completed")
        status, body = self.call(run_path, token=new_session)
        self.assertEqual(status, 200)
        self.assertEqual([event["event_type"] for event in json.loads(body)["events"]], ["started", "completed"])

        events_path = run_path + "/events"
        self.assertEqual(self.call(events_path)[0], 401)
        self.assertEqual(self.call(events_path, token=admin)[0], 404)
        status, body = self.call(events_path + "?limit=1", token=new_session)
        self.assertEqual(status, 200)
        first = json.loads(body)
        self.assertEqual([event["event_type"] for event in first["events"]], ["started"])
        self.assertEqual(first["next_after"], 0)
        status, body = self.call(events_path + "?limit=1&after=0", token=new_session)
        self.assertEqual(status, 200)
        second = json.loads(body)
        self.assertEqual([event["event_type"] for event in second["events"]], ["completed"])
        self.assertIsNone(second["next_after"])
        status, body = self.call(events_path + "?after=1", token=new_session)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["events"], [])
        self.assertEqual(self.call(events_path + "?limit=0", token=new_session)[0], 422)

        stream_path = events_path + "/stream"
        self.assertEqual(self.call(stream_path)[0], 401)
        self.assertEqual(self.call(stream_path, token=admin)[0], 404)
        status, raw = self.call(stream_path, token=new_session)
        self.assertEqual(status, 200)
        self.assertIn(b"id: 0\n", raw)
        self.assertIn(b"id: 1\n", raw)
        self.assertLess(raw.index(b"id: 0\n"), raw.index(b"id: 1\n"))
        request = Request(
            self.base + stream_path,
            headers={"Authorization": f"Bearer {new_session}", "Last-Event-ID": "0"},
        )
        with urlopen(request, timeout=10) as response:
            resumed = response.read()
            self.assertTrue(response.headers["Content-Type"].startswith("text/event-stream"))
        self.assertNotIn(b"id: 0\n", resumed)
        self.assertIn(b"id: 1\n", resumed)

        self.assertEqual(self.call(path, "DELETE", token=new_session)[0], 204)
        self.assertEqual(self.call(events_path, token=new_session)[0], 404)
        self.assertEqual(self.call(path, token=user)[0], 404)


if __name__ == "__main__":
    unittest.main()
