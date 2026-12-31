"""Offline tests for development-only Vertex access."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app.api.routes import llm as routes
from app.services import llm


class VertexTests(unittest.TestCase):
    def settings(self, **changes):
        values = {
            "environment": "development",
            "bootstrap_dev_users": True,
            "vertex_dev_enabled": True,
            "dev_user_email": "developer@example.com",
        }
        values.update(changes)
        return SimpleNamespace(**values)

    def test_access_requires_explicit_development_user(self):
        user = {"id": "test", "email": "developer@example.com", "role": "user"}
        for changes in (
            {"environment": "production"},
            {"bootstrap_dev_users": False},
            {"vertex_dev_enabled": False},
        ):
            with self.subTest(changes=changes), patch.object(routes, "get_settings", return_value=self.settings(**changes)):
                self.assertFalse(routes.vertex_allowed(user))
        with patch.object(routes, "get_settings", return_value=self.settings()):
            self.assertTrue(routes.vertex_allowed(user))
            self.assertFalse(routes.vertex_allowed({**user, "email": "other@example.com"}))
            self.assertFalse(routes.vertex_allowed({**user, "role": "admin"}))

    def test_generation_rejects_other_users_and_models(self):
        request = routes.GenerationRequest(
            provider="vertex_dev",
            model=llm.VERTEX_MODEL,
            messages=[{"role": "user", "content": "hello"}],
        )
        user = {"id": "test", "email": "other@example.com", "role": "user"}
        with patch.object(routes, "get_settings", return_value=self.settings()), \
             patch.object(routes, "enforce_rate_limit"), \
             patch.object(routes, "generate_vertex") as generate:
            with self.assertRaises(HTTPException) as error:
                routes.generate_response(request, None, user)
            self.assertEqual(error.exception.status_code, 403)
            generate.assert_not_called()

            user["email"] = "developer@example.com"
            request.model = "different-model"
            with self.assertRaises(HTTPException) as error:
                routes.generate_response(request, None, user)
            self.assertEqual(error.exception.status_code, 403)
            generate.assert_not_called()

            request.model = llm.VERTEX_MODEL
            generate.return_value = "hello"
            self.assertEqual(routes.generate_response(request, None, user), {"text": "hello"})

    def test_sdk_receives_fixed_project_region_model_and_adc(self):
        credentials = object()
        client = MagicMock()
        client.models.generate_content.return_value.text = "mock reply"
        messages = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
            {"role": "user", "content": "next"},
        ]
        with patch("google.auth.default", return_value=(credentials, None)) as default, \
             patch("google.genai.Client", return_value=client) as client_factory:
            self.assertEqual(llm.generate_vertex(messages), "mock reply")
        default.assert_called_once_with(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        self.assertEqual(client_factory.call_args.kwargs["project"], "nttdataips")
        self.assertEqual(client_factory.call_args.kwargs["location"], "global")
        self.assertIs(client_factory.call_args.kwargs["credentials"], credentials)
        call = client.models.generate_content.call_args.kwargs
        self.assertEqual(call["model"], "gemini-3.5-flash")
        self.assertEqual([item.role for item in call["contents"]], ["user", "model", "user"])
        client.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
