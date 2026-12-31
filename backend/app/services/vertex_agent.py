"""Internal Vertex chat-model adapter for the read-only agent graph."""

from uuid import uuid4

from google import genai
from google.genai import types
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.services.llm import VERTEX_LOCATION, VERTEX_MODEL, VERTEX_PROJECT

ALLOWED_TOOL = "current_utc_time"


class VertexAgentModel:
    """Translate a bounded LangChain tool conversation to the Vertex SDK."""

    def __init__(self, credentials):
        self._client = genai.Client(
            vertexai=True,
            project=VERTEX_PROJECT,
            location=VERTEX_LOCATION,
            credentials=credentials,
            http_options=types.HttpOptions(
                timeout=60000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        self._bound = False

    def bind_tools(self, tools):
        if len(tools) != 1 or tools[0].name != ALLOWED_TOOL:
            raise ValueError("Unsupported tool configuration")
        self._bound = True
        return self

    def invoke(self, messages):
        if not self._bound:
            raise ValueError("Tools must be bound before model invocation")
        contents = []
        for message in messages:
            if isinstance(message, HumanMessage):
                contents.append(types.Content(role="user", parts=[types.Part(text=message.content)]))
            elif isinstance(message, AIMessage):
                raw = message.additional_kwargs.get("vertex_content")
                if message.tool_calls:
                    if not isinstance(raw, dict):
                        raise ValueError("Missing Vertex function-call metadata")
                    contents.append(types.Content.model_validate(raw))
                elif isinstance(message.content, str):
                    contents.append(types.Content(role="model", parts=[types.Part(text=message.content)]))
                else:
                    raise ValueError("Unsupported assistant content")
            elif isinstance(message, ToolMessage):
                if message.name != ALLOWED_TOOL:
                    raise ValueError("Unsupported tool result")
                contents.append(types.Content(
                    role="user",
                    parts=[types.Part(function_response=types.FunctionResponse(
                        id=message.tool_call_id,
                        name=message.name,
                        response={"result": message.content},
                    ))],
                ))
            else:
                raise ValueError("Unsupported conversation message")

        declaration = types.FunctionDeclaration(
            name=ALLOWED_TOOL,
            description="Return the current UTC date and time in ISO 8601 format.",
            parameters_json_schema={"type": "object", "properties": {}, "additionalProperties": False},
        )
        response = self._client.models.generate_content(
            model=VERTEX_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                max_output_tokens=2048,
                tools=[types.Tool(function_declarations=[declaration])],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
        candidates = response.candidates or []
        if len(candidates) != 1 or candidates[0].content is None:
            raise ValueError("Invalid Vertex response")
        content = candidates[0].content
        text_parts = []
        calls = []
        for part in content.parts or []:
            if part.thought:
                continue
            if part.text is not None:
                text_parts.append(part.text)
            if part.function_call is not None:
                call = part.function_call
                if call.name != ALLOWED_TOOL or not isinstance(call.args or {}, dict):
                    raise ValueError("Unsupported Vertex function call")
                calls.append({
                    "name": call.name,
                    "args": call.args or {},
                    "id": call.id or str(uuid4()),
                    "type": "tool_call",
                })
        if len(calls) > 3:
            raise ValueError("Too many Vertex function calls")
        return AIMessage(
            content="".join(text_parts),
            tool_calls=calls,
            additional_kwargs={"vertex_content": content.model_dump(exclude_none=True)} if calls else {},
        )

    def close(self):
        self._client.close()
