"""Google Gemini generateContent API."""
import uuid
from collections.abc import AsyncIterator
from typing import Any

from ..errors import ProviderError
from .base import Adapter, ChatRequest, Completion, Msg, ToolCall


class GeminiAdapter(Adapter):
    family = "gemini"

    def headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.credential}

    def _contents(self, msgs: list[Msg]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in msgs:
            if m.role == "assistant":
                if m.raw and m.raw[0] == self.family:
                    parts = m.raw[1]
                else:
                    parts = [{"text": m.text}] if m.text else []
                    parts += [{"functionCall": {"name": c.name, "args": c.args}} for c in m.tool_calls]
                if parts:
                    out.append({"role": "model", "parts": parts})
                continue
            if m.role == "tool":
                parts = [{"functionResponse": {"name": m.tool_name, "response": {"result": m.text}}}]
            else:
                parts = [{"inlineData": {"mimeType": i.mime, "data": i.data}} for i in m.images]
                if m.text:
                    parts.append({"text": m.text})
            if out and out[-1]["role"] == "user":
                out[-1]["parts"] += parts
            else:
                out.append({"role": "user", "parts": parts})
        return out

    async def stream(self, req: ChatRequest) -> AsyncIterator[str | Completion]:
        gen: dict[str, Any] = {"maxOutputTokens": req.max_tokens, **req.extra}
        if req.temperature is not None:
            gen["temperature"] = req.temperature
        body: dict[str, Any] = {"contents": self._contents(req.messages), "generationConfig": gen}
        if req.system:
            body["systemInstruction"] = {"parts": [{"text": req.system}]}
        if req.tools:
            body["tools"] = [{"functionDeclarations": [
                {"name": t.name, "description": t.description, "parametersJsonSchema": t.parameters}
                for t in req.tools]}]
        done = Completion()
        raw: list[dict[str, Any]] = []
        async for ev in self.sse(f"/v1beta/models/{req.model}:streamGenerateContent?alt=sse", body):
            if reason := (ev.get("promptFeedback") or {}).get("blockReason"):
                raise ProviderError(f"The provider blocked this request ({reason}).", code="blocked")
            for cand in ev.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    raw.append(part)
                    if fc := part.get("functionCall"):
                        done.tool_calls.append(ToolCall(fc.get("id") or f"call_{uuid.uuid4().hex[:12]}", fc["name"],
                                                        fc.get("args") or {}))
                    elif part.get("text") and not part.get("thought"):
                        done.text += part["text"]
                        yield part["text"]
                done.stop = cand.get("finishReason") or done.stop
            if u := ev.get("usageMetadata"):
                done.input_tokens = u.get("promptTokenCount") or done.input_tokens
                done.output_tokens = (u.get("candidatesTokenCount") or 0) + (u.get("thoughtsTokenCount") or 0)
        done.raw = (self.family, raw)
        yield done

    async def list_models(self) -> list[dict[str, Any]]:
        data = (await self.request("GET", "/v1beta/models", params={"pageSize": 200})).json()
        return [{"id": m["name"].removeprefix("models/"), "label": m.get("displayName", ""),
                 "context_window": m.get("inputTokenLimit"), "max_output_tokens": m.get("outputTokenLimit")}
                for m in data.get("models", [])]

    async def embed(self, model: str, texts: list[str], *, query: bool = False) -> tuple[list[list[float]], int]:
        task = "RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT"
        body = {"requests": [{"model": f"models/{model}", "content": {"parts": [{"text": t}]}, "taskType": task}
                             for t in texts]}
        data = (await self.request("POST", f"/v1beta/models/{model}:batchEmbedContents", json=body)).json()
        return [e["values"] for e in data["embeddings"]], 0
