"""User-scoped provider credentials and fixed-endpoint text adapters."""

import base64
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings


class ProviderError(Exception):
    """Provider request failed without exposing upstream response contents."""


def _cipher() -> AESGCM:
    master = base64.urlsafe_b64decode(get_settings().mfa_encryption_key.get_secret_value())
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"opensource-ui/llm-credentials/v1").derive(master)
    return AESGCM(key)


def _context(user_id: object, provider: str) -> bytes:
    return f"llm-provider:v1:{user_id}:{provider}".encode("utf-8")


def encrypt_key(user_id: object, provider: str, api_key: str) -> str:
    nonce = os.urandom(12)
    encrypted = _cipher().encrypt(nonce, api_key.encode("utf-8"), _context(user_id, provider))
    return base64.urlsafe_b64encode(nonce + encrypted).decode("ascii")


def decrypt_key(user_id: object, provider: str, ciphertext: str) -> str:
    data = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
    return _cipher().decrypt(data[:12], data[12:], _context(user_id, provider)).decode("utf-8")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def generate(provider: str, model: str, api_key: str, messages: list[dict]) -> str:
    if provider == "openai":
        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}
        payload = {"model": model, "messages": [{"role": m["role"], "content": m["content"]} for m in messages], "max_tokens": 2048}
    elif provider == "anthropic":
        url = "https://api.anthropic.com/v1/messages"
        headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        payload = {"model": model, "messages": messages, "max_tokens": 2048}
    elif provider == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{quote(model, safe='')}:generateContent"
        headers = {"x-goog-api-key": api_key}
        payload = {"contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in messages], "generationConfig": {"maxOutputTokens": 2048}}
    else:
        raise ProviderError("Unsupported provider")
    headers["Content-Type"] = "application/json"
    request = Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with build_opener(ProxyHandler({}), _NoRedirect()).open(request, timeout=60) as response:
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ProviderError("Provider response exceeded size limit")
        result = json.loads(raw)
        if provider == "openai":
            text = result["choices"][0]["message"]["content"]
        elif provider == "anthropic":
            text = "".join(block.get("text", "") for block in result["content"] if block.get("type") == "text")
        else:
            text = "".join(part.get("text", "") for part in result["candidates"][0]["content"]["parts"])
        if not isinstance(text, str) or not text.strip():
            raise ProviderError("Provider returned no text")
        return text
    except (HTTPError, URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError, AttributeError, OSError) as exc:
        raise ProviderError("Provider request failed") from exc
