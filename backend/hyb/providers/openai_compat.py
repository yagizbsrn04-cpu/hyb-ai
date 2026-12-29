"""OpenAI Chat Completions, Embeddings and Audio APIs, and servers that copy them (Ollama, vLLM, LM Studio, HF)."""
from collections.abc import AsyncIterator
from typing import Any

from .base import Adapter, ChatRequest, Completion, Msg, ToolCall, Transcript, parse_args


class OpenAICompatAdapter(Adapter):
    family = "openai"
    token_field = "max_tokens"  # noqa: S105

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.credential}"} if self.credential else {}

    def _message(self, m: Msg) -> dict[str, Any]:
        if m.role == "tool":
            return {"role": "tool", "tool_call_id": m.tool_call_id, "content": m.text}
        if m.role == "assistant":
            out: dict[str, Any] = {"role": "assistant", "content": m.text or None}
            if m.tool_calls:
                out["tool_calls"] = [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": _dumps(c.args)}}
                    for c in m.tool_calls
                ]
            return out
        if not m.images:
            return {"role": "user", "content": m.text}
        parts: list[dict[str, Any]] = [{"type": "text", "text": m.text}] if m.text else []
        parts += [{"type": "image_url", "image_url": {"url": f"data:{i.mime};base64,{i.data}"}} for i in m.images]
        return {"role": "user", "content": parts}

    async def stream(self, req: ChatRequest) -> AsyncIterator[str | Completion]:
        messages = [{"role": "system", "content": req.system}] if req.system else []
        body: dict[str, Any] = {
            "model": req.model, "messages": messages + [self._message(m) for m in req.messages],
            "stream": True, "stream_options": {"include_usage": True}, self.token_field: req.max_tokens, **req.extra,
        }
        if req.temperature is not None:
            body["temperature"] = req.temperature
        if req.tools:
            body["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                              "parameters": t.parameters}} for t in req.tools]
        done = Completion()
        calls: dict[int, dict[str, str]] = {}
        async for ev in self.sse("/chat/completions", body):
            if usage := ev.get("usage"):
                done.input_tokens = usage.get("prompt_tokens") or 0
                done.output_tokens = usage.get("completion_tokens") or 0
            for choice in ev.get("choices") or []:
                delta = choice.get("delta") or {}
                if text := delta.get("content"):
                    done.text += text
                    yield text
                for tc in delta.get("tool_calls") or []:
                    slot = calls.setdefault(tc.get("index", len(calls)), {"id": "", "name": "", "args": ""})
                    slot["id"] = tc.get("id") or slot["id"]
                    fn = tc.get("function") or {}
                    slot["name"] += fn.get("name") or ""
                    slot["args"] += fn.get("arguments") or ""
                done.stop = choice.get("finish_reason") or done.stop
        done.tool_calls = [ToolCall(c["id"] or f"call_{i}", c["name"], parse_args(c["args"])) for i, c in calls.items()]
        yield done

    async def list_models(self) -> list[dict[str, Any]]:
        data = (await self.request("GET", "/models")).json()
        return [{"id": m["id"]} for m in data.get("data", [])]

    async def embed(self, model: str, texts: list[str], *, query: bool = False) -> tuple[list[list[float]], int]:
        data = (await self.request("POST", "/embeddings", json={"model": model, "input": texts})).json()
        rows = sorted(data["data"], key=lambda d: d.get("index", 0))
        return [r["embedding"] for r in rows], (data.get("usage") or {}).get("prompt_tokens") or 0

    async def transcribe(self, model: str, audio: bytes, filename: str) -> Transcript:
        # Response formats differ by model: whisper gives timestamps, diarize models give speakers, others text only.
        fields: dict[str, Any] = {"model": model}
        if "diarize" in model:
            fields |= {"response_format": "diarized_json", "chunking_strategy": "auto"}
        elif "whisper" in model:
            fields["response_format"] = "verbose_json"
        else:
            fields["response_format"] = "json"
        r = await self.request("POST", "/audio/transcriptions", data=fields, files={"file": (filename, audio)})
        data = r.json()
        segs = [{"start_ms": int(float(s["start"]) * 1000), "end_ms": int(float(s["end"]) * 1000),
                 "text": s["text"].strip(), "speaker": s.get("speaker")} for s in data.get("segments") or []]
        if not segs and data.get("text"):
            segs = [{"start_ms": None, "end_ms": None, "text": data["text"].strip(), "speaker": None}]
        return Transcript([s for s in segs if s["text"]], data.get("language"))

    async def speak(self, model: str, text: str, voice: str) -> tuple[bytes, str]:
        r = await self.request("POST", "/audio/speech", json={
            "model": model, "input": text, "voice": voice or "alloy", "response_format": "mp3"})
        return r.content, "mp3"


class OpenAIAdapter(OpenAICompatAdapter):
    # OpenAI's reasoning models reject max_tokens; the newer name works for all its chat models.
    token_field = "max_completion_tokens"  # noqa: S105


def _dumps(v: Any) -> str:
    import json
    return json.dumps(v, ensure_ascii=False)
