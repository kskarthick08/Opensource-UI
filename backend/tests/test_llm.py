"""Unit tests for LLM credentials, provider payloads, and request validation."""

import base64
import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from pydantic import SecretStr, ValidationError

from app.api.routes.llm import GenerationRequest, ProviderSettings
from app.services import llm


class Response:
    def __init__(self, body):
        self.stream = io.BytesIO(json.dumps(body).encode())

    def __enter__(self):
        return self.stream

    def __exit__(self, *args):
        self.stream.close()


class LlmTests(unittest.TestCase):
    def test_encryption_is_bound_to_user_and_provider(self):
        settings = SimpleNamespace(mfa_encryption_key=SecretStr(base64.urlsafe_b64encode(b"x" * 32).decode()))
        with patch.object(llm, "get_settings", return_value=settings):
            user = uuid4()
            ciphertext = llm.encrypt_key(user, "openai", "fake-secret")
            self.assertNotIn("fake-secret", ciphertext)
            self.assertEqual(llm.decrypt_key(user, "openai", ciphertext), "fake-secret")
            with self.assertRaises(InvalidTag):
                llm.decrypt_key(uuid4(), "openai", ciphertext)
            with self.assertRaises(InvalidTag):
                llm.decrypt_key(user, "gemini", ciphertext)

    def test_provider_requests_use_fixed_endpoints_and_extract_text(self):
        messages = [{"role": "user", "content": "hello"}]
        cases = (
            ("openai", "gpt-example", "https://api.openai.com/v1/chat/completions",
             {"choices": [{"message": {"content": "openai reply"}}]}, "openai reply"),
            ("anthropic", "claude-example", "https://api.anthropic.com/v1/messages",
             {"content": [{"type": "text", "text": "claude reply"}]}, "claude reply"),
            ("gemini", "gemini-example", "https://generativelanguage.googleapis.com/v1beta/models/gemini-example:generateContent",
             {"candidates": [{"content": {"parts": [{"text": "gemini reply"}]}}]}, "gemini reply"),
        )
        for provider, model, expected_url, response, expected in cases:
            with self.subTest(provider=provider):
                opener = SimpleNamespace(open=lambda req, timeout: Response(response))
                with patch.object(llm, "build_opener", return_value=opener) as build, \
                     patch.object(opener, "open", wraps=opener.open) as opened:
                    self.assertEqual(llm.generate(provider, model, "fake-secret", messages), expected)
                    request = opened.call_args.args[0]
                    self.assertEqual(request.full_url, expected_url)
                    self.assertEqual(opened.call_args.kwargs["timeout"], 60)
                    self.assertIsInstance(build.call_args.args[0], llm.ProxyHandler)
                    self.assertEqual(build.call_args.args[0].proxies, {})
                    self.assertIsInstance(build.call_args.args[1], llm._NoRedirect)
                    payload = json.loads(request.data)
                    if provider == "gemini":
                        self.assertEqual(payload["contents"][0]["parts"][0]["text"], "hello")
                    else:
                        self.assertEqual(payload["model"], model)
                        self.assertEqual(payload["messages"], messages)

    def test_settings_validation(self):
        self.assertEqual(ProviderSettings(api_key="fake-key", models=["  model-one  "]).models, ["model-one"])
        for models in ([], ["model", "model"], ["invalid model"]):
            with self.subTest(models=models), self.assertRaises(ValidationError):
                ProviderSettings(api_key="fake-key", models=models)
        with self.assertRaises(ValidationError):
            ProviderSettings(api_key="invalid\nkey", models=["model"])
        with self.assertRaises(ValidationError):
            GenerationRequest(provider="unknown", model="model", messages=[{"role": "user", "content": "hi"}])


if __name__ == "__main__":
    unittest.main()
