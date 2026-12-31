"""Request models for the REST and SSE API (doc 05)."""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ThreadCreate(BaseModel):
    persona_id: UUID | None = None
    model: str | None = None
    is_temporary: bool = False
    title: str | None = Field(default=None, max_length=200)


class ThreadPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    is_pinned: bool | None = None
    archived: bool | None = None
    active_leaf_id: UUID | None = None
    persona_id: UUID | None = None
    model: str | None = None
    settings: dict[str, Any] | None = None


class SendMessageIn(BaseModel):
    content: str = Field(default="", max_length=100_000)
    parent_id: UUID | None = None
    mode: Literal["send", "edit", "regenerate"] = "send"
    edit_of: UUID | None = None
    model: str | None = None
    persona_id: UUID | None = None
    tools: list[str] = Field(default_factory=list)
    mcp_exclude: list[str] = Field(default_factory=list)
    collection_ids: list[UUID] = Field(default_factory=list)
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    is_temporary: bool = False
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, ge=0, le=1)


EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class RegisterIn(BaseModel):
    email: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    password: str = Field(min_length=8, max_length=256)
    display_name: str = Field(min_length=1, max_length=80)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class ProfilePatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    avatar_url: str | None = Field(default=None, max_length=500)
    settings: dict[str, Any] | None = None


class PersonaIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    icon: str | None = Field(default=None, max_length=16)
    system_prompt: str = Field(default="", max_length=20_000)
    default_model: str | None = Field(default=None, max_length=100)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, ge=0, le=1)
    max_tokens: int | None = Field(default=None, gt=0, le=200_000)
    enabled_tools: list[str] = Field(default_factory=list, max_length=20)
    conversation_starters: list[str] = Field(default_factory=list, max_length=8)
    visibility: Literal["private", "shared", "public"] = "private"


class PersonaPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    icon: str | None = Field(default=None, max_length=16)
    system_prompt: str | None = Field(default=None, max_length=20_000)
    default_model: str | None = Field(default=None, max_length=100)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, ge=0, le=1)
    max_tokens: int | None = Field(default=None, gt=0, le=200_000)
    enabled_tools: list[str] | None = Field(default=None, max_length=20)
    conversation_starters: list[str] | None = Field(default=None, max_length=8)
    visibility: Literal["private", "shared", "public"] | None = None


class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=1000)
    category: str = Field(default="general", max_length=40)


class MemoryPatch(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=1000)
    category: str | None = Field(default=None, max_length=40)
    is_enabled: bool | None = None


class MemorySettingsIn(BaseModel):
    enabled: bool


class AdminUserPatch(BaseModel):
    role: Literal["admin", "user"] | None = None
    is_active: bool | None = None


class EndpointIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    provider: Literal["vertex_ai", "openai_compatible"]
    base_url: str | None = Field(default=None, max_length=500)
    config: dict[str, Any] = Field(default_factory=dict)
    api_key: str | None = Field(default=None, max_length=500)


class EndpointPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    base_url: str | None = Field(default=None, max_length=500)
    config: dict[str, Any] | None = None
    api_key: str | None = Field(default=None, max_length=500)
    is_enabled: bool | None = None


class ModelIn(BaseModel):
    alias: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")
    endpoint_id: UUID
    upstream_name: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=1, max_length=100)
    supports_vision: bool = False
    supports_reasoning: bool = False
    supports_tools: bool = False
    context_window: int | None = Field(default=None, gt=0)
    reasoning_format: Literal["think_tags", "reasoning_content", "none"] | None = None
    visibility: Literal["all", "admin", "restricted"] = "all"
    sort_order: int = 0


class ModelPatch(BaseModel):
    upstream_name: str | None = Field(default=None, min_length=1, max_length=200)
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    supports_vision: bool | None = None
    supports_reasoning: bool | None = None
    supports_tools: bool | None = None
    context_window: int | None = Field(default=None, gt=0)
    reasoning_format: Literal["think_tags", "reasoning_content", "none"] | None = None
    visibility: Literal["all", "admin", "restricted"] | None = None
    is_enabled: bool | None = None
    sort_order: int | None = None


class ModelPermissionsIn(BaseModel):
    user_ids: list[UUID] = Field(max_length=1000)


class SettingIn(BaseModel):
    value: Any


class McpAuthIn(BaseModel):
    type: Literal["none", "bearer", "header"] = "none"
    token: str | None = Field(default=None, max_length=2000)
    headers: dict[str, str] = Field(default_factory=dict, max_length=10)


class McpServerIn(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,31}$")
    display_name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    scope: Literal["user", "global"] = "user"
    transport: Literal["streamable_http", "sse", "stdio"] = "streamable_http"
    url: str | None = Field(default=None, max_length=500)
    command: str | None = Field(default=None, max_length=200)
    args: list[str] = Field(default_factory=list, max_length=20)
    env: dict[str, str] = Field(default_factory=dict, max_length=20)
    auth: McpAuthIn = Field(default_factory=McpAuthIn)
    call_timeout_s: int = Field(default=30, ge=1, le=300)
    max_calls_per_run: int = Field(default=20, ge=1, le=200)
    requires_approval: bool = False


class McpServerPatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    url: str | None = Field(default=None, max_length=500)
    auth: McpAuthIn | None = None
    call_timeout_s: int | None = Field(default=None, ge=1, le=300)
    max_calls_per_run: int | None = Field(default=None, ge=1, le=200)
    requires_approval: bool | None = None
    is_enabled: bool | None = None


class McpTestIn(BaseModel):
    tool: str = Field(max_length=100)
    args: dict[str, Any] = Field(default_factory=dict)


class McpPreferenceIn(BaseModel):
    is_enabled: bool


class PersonaMcpItem(BaseModel):
    server_id: UUID
    allowed_tools: list[str] | None = None


class PersonaMcpIn(BaseModel):
    items: list[PersonaMcpItem] = Field(max_length=50)


class MessagePatch(BaseModel):
    feedback: Literal[-1, 0, 1] | None = None
    feedback_comment: str | None = Field(default=None, max_length=2000)
