"""Opt-in integration test against an isolated, disposable PostgreSQL database."""

import os
import unittest
from uuid import uuid4
from unittest.mock import patch

from fastapi import HTTPException

from app.api.routes import llm
from app.db.session import initialize, pool


@unittest.skipUnless(os.getenv("LLM_TEST_DATABASE") == "1", "requires isolated PostgreSQL")
class ProviderDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        initialize()
        cls.user_a = {"id": uuid4()}
        cls.user_b = {"id": uuid4()}
        with pool.connection() as conn:
            for user in (cls.user_a, cls.user_b):
                conn.execute(
                    "INSERT INTO users (id, email, display_name, password_hash, role) VALUES (%s, %s, %s, %s, %s)",
                    (user["id"], f"{user['id']}@example.com", "Test", "unused", "user"),
                )

    @classmethod
    def tearDownClass(cls):
        with pool.connection() as conn:
            conn.execute("DELETE FROM users WHERE id IN (%s, %s)", (cls.user_a["id"], cls.user_b["id"]))
        pool.close()

    def test_persisted_turn_lifecycle_and_isolation(self):
        from app.api.routes import runs, threads

        user = {**self.user_a, "session_id": None}
        other = {**self.user_b, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread = threads.create_thread(threads.CreateThread(), user)
            thread_id = thread["id"]
            body = runs.TurnRequest(
                run_id=uuid4(),
                message_id=uuid4(),
                revision=0,
                provider="openai",
                model="example",
                content="Hello",
            )
            with patch.object(runs, "generate_response", return_value={"text": "Hi"}) as generate:
                result = runs.create_turn(thread_id, body, None, user)
                self.assertEqual(result["run"]["status"], "completed")
                self.assertEqual(result["revision"], 2)
                retry = runs.create_turn(thread_id, body, None, user)
                self.assertEqual(retry["run"]["status"], "completed")
                generate.assert_called_once()
                with self.assertRaises(HTTPException) as exc:
                    runs.create_turn(thread_id, body.model_copy(update={"content": "Different"}), None, user)
                self.assertEqual(exc.exception.status_code, 409)
                with self.assertRaises(HTTPException) as exc:
                    runs.get_run(thread_id, body.run_id, other)
                self.assertEqual(exc.exception.status_code, 404)
                history = threads.list_messages(thread_id, after=-1, limit=100, user=user)
                self.assertEqual(
                    [(item["role"], item["content"]) for item in history["messages"]],
                    [("user", "Hello"), ("assistant", "Hi")],
                )
                events = runs.get_run(thread_id, body.run_id, user)["events"]
                self.assertEqual([event["event_type"] for event in events], ["started", "completed"])

            failed = runs.TurnRequest(
                run_id=uuid4(),
                message_id=uuid4(),
                revision=2,
                provider="openai",
                model="example",
                content="Again",
            )
            with patch.object(runs, "generate_response", side_effect=HTTPException(502, "secret")):
                with self.assertRaises(HTTPException) as exc:
                    runs.create_turn(thread_id, failed, None, user)
                self.assertEqual(exc.exception.status_code, 502)
                self.assertNotIn("secret", str(exc.exception.detail))
            self.assertEqual(runs.get_run(thread_id, failed.run_id, user)["run"]["status"], "failed")

    def test_cancelled_run_rejects_late_provider_response(self):
        from app.api.routes import runs, threads

        user = {**self.user_a, "session_id": None}
        other = {**self.user_b, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread_id = threads.create_thread(threads.CreateThread(), user)["id"]
            body = runs.TurnRequest(
                run_id=uuid4(),
                message_id=uuid4(),
                revision=0,
                provider="openai",
                model="example",
                content="Hello",
            )

            def cancel_during_generation(*_args):
                with self.assertRaises(HTTPException) as error:
                    runs.cancel_run(thread_id, body.run_id, other)
                self.assertEqual(error.exception.status_code, 404)
                self.assertEqual(runs.cancel_run(thread_id, body.run_id, user)["run"]["status"], "cancelled")
                self.assertEqual(runs.cancel_run(thread_id, body.run_id, user)["run"]["status"], "cancelled")
                return {"text": "Late response"}

            with patch.object(runs, "generate_response", side_effect=cancel_during_generation):
                response = runs.create_turn(thread_id, body, None, user)
            self.assertEqual(response.status_code, 409)
            result = runs.get_run(thread_id, body.run_id, user)
            self.assertEqual(result["run"]["status"], "cancelled")
            self.assertEqual([event["event_type"] for event in result["events"]], ["started", "cancelled"])
            history = threads.list_messages(thread_id, after=-1, limit=100, user=user)
            self.assertEqual([message["role"] for message in history["messages"]], ["user"])

    def test_expired_run_rejects_late_provider_response(self):
        from app.api.routes import runs, threads

        user = {**self.user_a, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread = threads.create_thread(threads.CreateThread(), user)
            thread_id = thread["id"]
            body = runs.TurnRequest(
                run_id=uuid4(),
                message_id=uuid4(),
                revision=0,
                provider="openai",
                model="example",
                content="Hello",
            )

            def delayed_response(*args):
                with pool.connection() as conn:
                    conn.execute(
                        "UPDATE chat_runs SET updated_at = now() - interval '6 minutes' WHERE thread_id = %s AND id = %s",
                        (thread_id, body.run_id),
                    )
                return {"text": "Too late"}

            with patch.object(runs, "generate_response", side_effect=delayed_response):
                response = runs.create_turn(thread_id, body, None, user)
            self.assertEqual(response.status_code, 409)
            run = runs.get_run(thread_id, body.run_id, user)
            self.assertEqual(run["run"]["status"], "failed")
            self.assertEqual(run["run"]["error_code"], "run_expired")
            self.assertEqual([event["event_type"] for event in run["events"]], ["started", "expired"])
            history = threads.list_messages(thread_id, after=-1, limit=100, user=user)
            self.assertEqual([message["role"] for message in history["messages"]], ["user"])

    def test_encrypted_storage_update_and_user_isolation(self):
        with patch.object(llm, "enforce_rate_limit"):
            first = llm.ProviderSettings(api_key="fake-test-secret", models=["model-a"])
            result = llm.save_provider("openai", first, self.user_a)
            self.assertNotIn("fake-test-secret", str(result))
            self.assertEqual(llm.list_providers(self.user_b), {"providers": []})

            with pool.connection() as conn:
                row = conn.execute(
                    "SELECT encrypted_api_key FROM llm_provider_settings WHERE user_id = %s AND provider = %s",
                    (self.user_a["id"], "openai"),
                ).fetchone()
            self.assertNotIn("fake-test-secret", row["encrypted_api_key"])

            llm.save_provider("openai", llm.ProviderSettings(models=["model-b"]), self.user_a)
            with pool.connection() as conn:
                updated = conn.execute(
                    "SELECT encrypted_api_key, models FROM llm_provider_settings WHERE user_id = %s AND provider = %s",
                    (self.user_a["id"], "openai"),
                ).fetchone()
            self.assertEqual(updated["encrypted_api_key"], row["encrypted_api_key"])
            self.assertEqual(updated["models"], ["model-b"])

            request = llm.GenerationRequest(
                provider="openai", model="model-b", messages=[{"role": "user", "content": "hello"}]
            )
            with self.assertRaises(HTTPException):
                llm.generate_response(request, None, self.user_b)
            with patch.object(llm, "generate", return_value="fake response") as generate:
                self.assertEqual(llm.generate_response(request, None, self.user_a), {"text": "fake response"})
                self.assertEqual(generate.call_args.args[2], "fake-test-secret")

            llm.delete_provider("openai", self.user_b)
            self.assertEqual(len(llm.list_providers(self.user_a)["providers"]), 1)
            llm.delete_provider("openai", self.user_a)
            self.assertEqual(llm.list_providers(self.user_a), {"providers": []})


if __name__ == "__main__":
    unittest.main()
