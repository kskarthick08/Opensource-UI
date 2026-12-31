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
