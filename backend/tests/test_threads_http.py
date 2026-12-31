"""HTTP integration tests for user-owned threads against isolated PostgreSQL."""

import json
import os
import unittest
from uuid import uuid4

from test_llm_http import ProviderHttpFixture


@unittest.skipUnless(os.getenv("LLM_TEST_DATABASE") == "1", "requires isolated PostgreSQL")
class ThreadHttpTests(ProviderHttpFixture, unittest.TestCase):
    def test_thread_lifecycle_and_isolation(self):
        def login(email, password):
            status, body = self.call(
                "/api/auth/login", "POST", {"email": email, "password": password}
            )
            self.assertEqual(status, 200)
            return json.loads(body)["access_token"]

        user = login("llm-user@example.com", "test-password-user")
        admin = login("llm-admin@example.com", "test-password-admin")
        self.assertEqual(self.call("/api/chat/threads")[0], 401)
        self.assertEqual(self.call("/api/chat/threads", "POST", {}, user, origin=False)[0], 403)

        status, body = self.call("/api/chat/threads", "POST", {"title": "  First  "}, user)
        self.assertEqual(status, 201)
        thread = json.loads(body)
        self.assertEqual(thread["title"], "First")
        self.assertEqual(thread["revision"], 0)
        path = "/api/chat/threads/" + thread["id"]

        self.assertEqual(self.call(path, token=admin)[0], 404)
        self.assertEqual(self.call(path, "PATCH", {"title": "Other", "revision": 0}, admin)[0], 404)
        self.assertEqual(self.call(path, "DELETE", token=admin)[0], 404)
        self.assertEqual(self.call(path, token=user)[0], 200)
        self.assertEqual(self.call(path, "PATCH", {"title": "Updated", "revision": 0}, user)[0], 200)
        self.assertEqual(self.call(path, "PATCH", {"title": "Stale", "revision": 0}, user)[0], 409)
        self.assertEqual(self.call("/api/chat/threads", "POST", {"title": "   "}, user)[0], 422)

        messages_path = path + "/messages"
        message = {"id": str(uuid4()), "content": "First message", "revision": 1}
        self.assertEqual(self.call(messages_path, token=admin)[0], 404)
        self.assertEqual(self.call(messages_path, "POST", message, admin)[0], 404)
        status, body = self.call(messages_path, "POST", message, user)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["revision"], 2)
        status, body = self.call(messages_path, "POST", message, user)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["revision"], 2)
        self.assertEqual(self.call(messages_path, "POST", {**message, "content": "Changed"}, user)[0], 409)
        self.assertEqual(self.call(messages_path, "POST", {"id": str(uuid4()), "content": "Stale", "revision": 1}, user)[0], 409)
        status, body = self.call(messages_path, token=user)
        self.assertEqual(status, 200)
        self.assertEqual([item["content"] for item in json.loads(body)["messages"]], ["First message"])

        status, body = self.call("/api/chat/threads?q=upDATed", token=user)
        self.assertEqual(status, 200)
        self.assertIn(thread["id"], [entry["id"] for entry in json.loads(body)["threads"]])
        status, body = self.call("/api/chat/threads?q=MESSage", token=user)
        self.assertEqual(status, 200)
        self.assertIn(thread["id"], [entry["id"] for entry in json.loads(body)["threads"]])
        status, body = self.call("/api/chat/threads?q=MESSage", token=admin)
        self.assertEqual(status, 200)
        self.assertNotIn(thread["id"], [entry["id"] for entry in json.loads(body)["threads"]])
        status, body = self.call("/api/chat/threads?q=%25", token=user)
        self.assertEqual(status, 200)
        self.assertNotIn(thread["id"], [entry["id"] for entry in json.loads(body)["threads"]])
        self.assertEqual(self.call("/api/chat/threads?q=" + ("a" * 201), token=user)[0], 422)

        status, body = self.call(messages_path + "?after=0", token=user)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["messages"], [])

        turn = {
            "run_id": str(uuid4()), "message_id": str(uuid4()), "revision": 2,
            "provider": "openai", "model": "unconfigured-model", "content": "Hello",
        }
        run_path = path + "/runs/" + turn["run_id"]
        self.assertEqual(self.call(path + "/turns", "POST", turn, admin)[0], 404)
        self.assertEqual(self.call(run_path, token=admin)[0], 404)
        self.assertEqual(self.call(path + "/turns", "POST", turn, user)[0], 502)
        status, body = self.call(run_path, token=user)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["run"]["status"], "failed")
        self.assertEqual([event["event_type"] for event in json.loads(body)["events"]], ["started", "failed"])
        status, body = self.call(path + "/turns", "POST", turn, user)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["run"]["status"], "failed")

        user_new_session = login("llm-user@example.com", "test-password-user")
        status, body = self.call("/api/chat/threads", token=user_new_session)
        self.assertEqual(status, 200)
        self.assertIn(thread["id"], [entry["id"] for entry in json.loads(body)["threads"]])
        self.assertEqual(self.call(path, "DELETE", token=user_new_session)[0], 204)
        self.assertEqual(self.call(path, token=user)[0], 404)


if __name__ == "__main__":
    unittest.main()
