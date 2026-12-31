"""Vertex AI Configuration API — activate and configure Google Vertex AI models.

Mirrors NTT_Data_Hackathon_27/backend/app/api/vertex_config.py adapted for MOA.

Endpoints:
  GET  /vertex/status         — check if Vertex AI is configured and reachable
  POST /vertex/activate       — register Vertex AI as a model provider
  GET  /vertex/models         — list available Gemini model names
  POST /vertex/test           — test a Vertex AI model with a minimal call
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.deps import current_user, Deps, get_deps

log = logging.getLogger("moa.api.vertex")
router = APIRouter(prefix="/vertex", tags=["vertex"])

# Curated list of Gemini model names for Vertex AI
VERTEX_GEMINI_MODELS = [
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
    "gemini-1.5-pro",
    "gemini-1.5-flash",
    "gemini-1.0-pro",
]


class VertexActivateRequest(BaseModel):
    role: str = "default"           # planner | researcher | coder | reviewer | critic | responder | default
    model_name: str = "gemini-2.0-flash"
    location: Optional[str] = None  # defaults to settings.google_cloud_location


class VertexTestRequest(BaseModel):
    model_name: str = "gemini-2.0-flash"
    prompt: str = "Reply with one word: ready"


@router.get("/status")
async def vertex_status(user=Depends(current_user)):
    """Check Vertex AI configuration status."""
    settings = get_settings()
    configured = bool(settings.google_cloud_project)
    return {
        "configured": configured,
        "project": settings.google_cloud_project or None,
        "location": settings.google_cloud_location,
        "embedding_model": settings.embedding_model,
        "aml_investigation_model": settings.aml_investigation_model,
        "aml_drafting_model": settings.aml_drafting_model,
        "note": "Vertex AI authenticates via Application Default Credentials (ADC). No API key needed.",
    }


@router.get("/models")
async def list_vertex_models(user=Depends(current_user)):
    """Return curated list of supported Gemini model names for Vertex AI."""
    return {"models": VERTEX_GEMINI_MODELS}


@router.post("/activate")
async def activate_vertex(
    request: VertexActivateRequest,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """
    Register a Vertex AI Gemini model as a model_providers entry for a given role.
    This allows the agent graph to use Vertex AI for specific roles.
    """
    import json
    import uuid
    settings = get_settings()
    if not settings.google_cloud_project:
        raise HTTPException(
            status_code=400,
            detail="GOOGLE_CLOUD_PROJECT is not set. Configure it in your environment before activating Vertex AI.",
        )

    if request.model_name not in VERTEX_GEMINI_MODELS:
        raise HTTPException(
            status_code=400,
            detail=f"Model '{request.model_name}' is not in the supported Gemini model list.",
        )

    provider_id = str(uuid.uuid4())
    location = request.location or settings.google_cloud_location

    async with deps.pool.connection() as conn:
        # Deactivate any existing google_vertex provider for this role
        await conn.execute(
            "UPDATE model_providers SET is_active = false "
            "WHERE provider = 'google_vertex' AND role = %s AND user_id = %s",
            (request.role, str(user.user_id)),
        )
        await conn.execute(
            "INSERT INTO model_providers "
            "(id, user_id, provider, model_name, auth_mode, params, role, is_active) "
            "VALUES (%s, %s, 'google_vertex', %s, 'none', %s::jsonb, %s, true)",
            (
                provider_id, str(user.user_id), request.model_name,
                json.dumps({"project": settings.google_cloud_project, "location": location}),
                request.role,
            ),
        )

    return {
        "id": provider_id,
        "provider": "google_vertex",
        "model_name": request.model_name,
        "role": request.role,
        "location": location,
        "project": settings.google_cloud_project,
    }


@router.post("/test")
async def test_vertex(
    request: VertexTestRequest,
    user=Depends(current_user),
):
    """
    Send a minimal test prompt to a Vertex AI Gemini model.
    Returns the response text and latency to verify connectivity.
    """
    import time
    settings = get_settings()
    if not settings.google_cloud_project:
        raise HTTPException(
            status_code=400,
            detail="GOOGLE_CLOUD_PROJECT is not set.",
        )
    try:
        from langchain_google_vertexai import ChatVertexAI
        llm = ChatVertexAI(
            model_name=request.model_name,
            project=settings.google_cloud_project,
            location=settings.google_cloud_location,
            temperature=0,
            max_output_tokens=64,
        )
        t0 = time.monotonic()
        resp = await llm.ainvoke(request.prompt)
        latency_ms = int((time.monotonic() - t0) * 1000)
        content = resp.content if hasattr(resp, "content") else str(resp)
        return {
            "status": "ok",
            "model": request.model_name,
            "response": content[:200],
            "latency_ms": latency_ms,
            "project": settings.google_cloud_project,
            "location": settings.google_cloud_location,
        }
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Vertex AI test failed: {str(exc)[:300]}",
        )
