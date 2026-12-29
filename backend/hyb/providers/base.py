"""Provider-neutral message format and adapter interface."""
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from ..errors import ProviderError

Capability = Literal["chat", "vision", "tools", "embeddings", "stt", "tts"]
CAPABILITIES: tuple[str, ...] = ("chat", "vision", "tools", "embeddings", "stt", "tts")


@dataclass
class ImagePart:
    mime: str
    data: str  # base64


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class Msg:
    role: Literal["user", "assistant", "tool"]
    text: str = ""
    images: list[ImagePart] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str = ""
    tool_name: str = ""
    # Provider-native content of an assistant turn. Some APIs need it echoed back unchanged
    # (signatures, reasoning blocks). Only the adapter family that made it reads it.
    raw: tuple[str, Any] | None = None


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass
class ChatRequest:
    model: str
    messages: list[Msg]
    system: str = ""
    tools: list[ToolSpec] = field(default_factory=list)
    max_tokens: int = 4096
    temperature: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Completion:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    stop: str = ""
    raw: tuple[str, Any] | None = None


@dataclass
class Transcript:
    segments: list[dict[str, Any]]  # start_ms, end_ms, text, speaker
    language: str | None = None


class Adapter:
    """stream() yields text pieces as str, then exactly one Completion."""

    family = ""

    def __init__(self, base_url: str, credential: str | None, timeout: float = 120,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.credential = credential or ""
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=10), headers=self.headers(), transport=transport,
            follow_redirects=False,
        )

    def headers(self) -> dict[str, str]:
        return {}

    async def close(self) -> None:
        await self.client.aclose()

    def stream(self, req: ChatRequest) -> AsyncIterator[str | Completion]:
        raise ProviderError("This provider does not support chat.", code="unsupported")

    async def list_models(self) -> list[dict[str, Any]]:
        raise ProviderError("This provider cannot list its models.", code="unsupported")

    async def embed(self, model: str, texts: list[str], *, query: bool = False) -> tuple[list[list[float]], int]:
        raise ProviderError("This provider does not support embeddings.", code="unsupported")

    async def transcribe(self, model: str, audio: bytes, filename: str) -> Transcript:
        raise ProviderError("This provider does not support transcription.", code="unsupported")

    async def speak(self, model: str, text: str, voice: str) -> tuple[bytes, str]:
        raise ProviderError("This provider does not support speech.", code="unsupported")

    # Shared HTTP helpers

    async def request(self, method: str, path: str, **kw: Any) -> httpx.Response:
        try:
            r = await self.client.request(method, self.base_url + path, **kw)
        except httpx.TimeoutException:
            raise ProviderError("The provider did not answer in time.", retryable=True, code="timeout") from None
        except httpx.HTTPError as e:
            raise ProviderError(f"Could not reach the provider ({type(e).__name__}).", retryable=True,
                                code="unreachable") from None
        if r.status_code >= 300:
            raise http_error(r.status_code, r.text)
        return r

    async def sse(self, path: str, body: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        try:
            async with self.client.stream("POST", self.base_url + path, json=body) as r:
                if r.status_code >= 300:
                    raise http_error(r.status_code, (await r.aread()).decode(errors="replace"))
                async for line in r.aiter_lines():
                    if line.startswith("data:"):
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            return
                        if payload:
                            yield json.loads(payload)
        except httpx.TimeoutException:
            raise ProviderError("The provider did not answer in time.", retryable=True, code="timeout") from None
        except httpx.HTTPError as e:
            raise ProviderError(f"The connection to the provider was lost ({type(e).__name__}).", retryable=True,
                                code="unreachable") from None
        except json.JSONDecodeError:
            raise ProviderError("The provider sent a malformed response.", retryable=True) from None


def http_error(status: int, body: str) -> ProviderError:
    detail = ""
    try:
        data = json.loads(body)
        if isinstance(data, list) and data:
            data = data[0]
        err = data.get("error", data) if isinstance(data, dict) else {}
        detail = str(err.get("message", "")) if isinstance(err, dict) else str(err)
    except ValueError:
        pass
    if status in (401, 403):
        # Some providers echo part of the key here, so the detail is dropped.
        return ProviderError("The provider rejected the API key or its permissions.", code="auth_failed")
    if status == 404:
        return ProviderError(f"The provider does not know this model or address. {detail[:200]}".strip(), code="not_found")
    if status == 429:
        return ProviderError("The provider's rate limit or quota is used up.", retryable=True, code="provider_rate_limit")
    if status >= 500:
        return ProviderError(f"The provider had an internal error ({status}).", retryable=True)
    return ProviderError(f"The provider refused the request ({status}). {detail[:300]}".strip())


def parse_args(raw: str) -> dict[str, Any]:
    """Tool arguments that are not a JSON object are passed on so validation can report them to the model."""
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return {"_invalid_json": raw[:500]}
    return value if isinstance(value, dict) else {"_invalid_json": raw[:500]}
