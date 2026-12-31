"""Real-service adapters for ingestion: MinIO object storage and Vertex AI embeddings.

Thin on purpose: the pipeline is tested with fakes, and these only translate to the SDK calls.
Blocking SDKs run in a thread so they never stall the event loop.
"""
from __future__ import annotations

import asyncio
import io
from typing import Any

from app.core.config import Settings


def minio_client(settings: Settings) -> Any:
    from minio import Minio

    return Minio(settings.minio_endpoint, access_key=settings.minio_access_key,
                 secret_key=settings.minio_secret_key, secure=settings.minio_secure)


class ObjectStore:
    def __init__(self, settings: Settings) -> None:
        self._client = minio_client(settings)
        self._bucket = settings.minio_bucket

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        def _put() -> None:
            self._client.put_object(self._bucket, key, io.BytesIO(data), len(data), content_type=content_type)

        await asyncio.to_thread(_put)

    async def get(self, key: str) -> bytes:
        def _get() -> bytes:
            resp = self._client.get_object(self._bucket, key)
            try:
                return resp.read()
            finally:
                resp.close()
                resp.release_conn()

        return await asyncio.to_thread(_get)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.remove_object, self._bucket, key)


def vertex_embedder(settings: Settings) -> Any:
    """Returns `async def embed(texts) -> list[vector]` backed by Vertex AI (Application Default Credentials)."""
    from langchain_google_vertexai import VertexAIEmbeddings

    model = VertexAIEmbeddings(model_name=settings.embedding_model, project=settings.google_cloud_project or None,
                               location=settings.google_cloud_location)

    async def embed(texts: list[str]) -> list[list[float]]:
        return [list(v) for v in await model.aembed_documents(texts)]

    return embed
