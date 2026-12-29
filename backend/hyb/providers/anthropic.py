"""Anthropic Messages API."""
from collections.abc import AsyncIterator
from typing import Any

from ..errors import ProviderError
from .base import Adapter, ChatRequest, Completion, Msg, ToolCall, parse_args


class AnthropicAdapter(Adapter):
    family = "anthropic"

    def headers(self) -> dict[str, str]:
        return {"x-api-key": self.credential, "anthropic-version": "2023-06-01"}

    def _messages(self, msgs: list[Msg]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in msgs:
            if m.role == "assistant":
                if m.raw and m.raw[0] == self.family:
                    content = m.raw[1]
                else:
                    content = [{"type": "text", "text": m.text}] if m.text.strip() else []
                    content += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.args} for c in m.tool_calls]
                if content:
                    out.append({"role": "assistant", "content": content})
                continue
            if m.role == "tool":
                blocks: list[dict[str, Any]] = [
                    {"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.text or "(empty)"}]
            else:
                blocks = [{"type": "image", "source": {"type": "base64", "media_type": i.mime, "data": i.data}}
                          for i in m.images]
                if m.text.strip():
                    blocks.append({"type": "text", "text": m.text})
            # All results of one tool turn must sit in a single user message.
            if out and out[-1]["role"] == "user":
                out[-1]["content"] += blocks
            else:
                out.append({"role": "user", "content": blocks})
        return out

    async def stream(self, req: ChatRequest) -> AsyncIterator[str | Completion]:
        body: dict[str, Any] = {"model": req.model, "max_tokens": req.max_tokens, "stream": True,
                                "messages": self._messages(req.messages), **req.extra}
        if req.system:
            body["system"] = req.system
        if req.temperature is not None:
            body["temperature"] = req.temperature
        if req.tools:
            body["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.parameters}
                             for t in req.tools]
        done = Completion()
        blocks: dict[int, dict[str, Any]] = {}
        partial: dict[int, str] = {}
        async for ev in self.sse("/v1/messages", body):
            kind = ev.get("type")
            if kind == "message_start":
                u = ev["message"].get("usage") or {}
                done.input_tokens = sum(u.get(k) or 0 for k in (
                    "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            elif kind == "content_block_start":
                blocks[ev["index"]] = dict(ev["content_block"])
            elif kind == "content_block_delta":
                b, d = blocks[ev["index"]], ev["delta"]
                if d["type"] == "text_delta":
                    b["text"] = b.get("text", "") + d["text"]
                    done.text += d["text"]
                    yield d["text"]
                elif d["type"] == "input_json_delta":
                    partial[ev["index"]] = partial.get(ev["index"], "") + d["partial_json"]
                elif d["type"] == "thinking_delta":
                    b["thinking"] = b.get("thinking", "") + d["thinking"]
                elif d["type"] == "signature_delta":
                    b["signature"] = b.get("signature", "") + d["signature"]
            elif kind == "message_delta":
                done.output_tokens = (ev.get("usage") or {}).get("output_tokens") or done.output_tokens
                done.stop = ev["delta"].get("stop_reason") or ""
            elif kind == "error":
                err = ev.get("error") or {}
                raise ProviderError(f"The provider reported an error: {err.get('message', 'unknown')[:200]}",
                                    retryable=err.get("type") in ("overloaded_error", "api_error", "rate_limit_error"))
        for i, b in sorted(blocks.items()):
            if b["type"] == "tool_use":
                b["input"] = parse_args(partial.get(i, ""))
                done.tool_calls.append(ToolCall(b["id"], b["name"], b["input"]))
        content = [b for _, b in sorted(blocks.items()) if not (b["type"] == "text" and not b.get("text", "").strip())]
        done.raw = (self.family, content)
        yield done

    async def list_models(self) -> list[dict[str, Any]]:
        data = (await self.request("GET", "/v1/models", params={"limit": 200})).json()
        return [{"id": m["id"], "label": m.get("display_name", "")} for m in data.get("data", [])]
