"""Adapters are checked against the documented wire formats with recorded-style responses."""
import json

import httpx
import pytest

from devtools import fake_provider
from hyb.errors import NoModel, ProviderError
from hyb.providers.anthropic import AnthropicAdapter
from hyb.providers.base import ChatRequest, Completion, ImagePart, Msg, ToolCall, ToolSpec
from hyb.providers.gemini import GeminiAdapter
from hyb.providers.openai_compat import OpenAIAdapter

TOOL = ToolSpec("add", "Add", {"type": "object", "properties": {"a": {"type": "integer"}}})


def capture(events, sent):
    def handler(req: httpx.Request) -> httpx.Response:
        sent.append((req, json.loads(req.content)))
        return httpx.Response(200, text="".join(f"data: {json.dumps(e)}\n\n" for e in events))
    return httpx.MockTransport(handler)


async def collect(adapter, req):
    out = [x async for x in adapter.stream(req)]
    return "".join(x for x in out if isinstance(x, str)), out[-1]


async def test_anthropic_wire_format():
    sent = []
    events = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 10, "cache_read_input_tokens": 5}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "SIG"}},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Hi"}},
        {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "id": "t1", "name": "add", "input": {}}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"a":'}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": " 2}"}},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 7}},
        {"type": "message_stop"}]
    a = AnthropicAdapter("https://x", "KEY", transport=capture(events, sent))
    text, done = await collect(a, ChatRequest("m", [Msg("user", "look", [ImagePart("image/png", "QQ==")])], "SYS", [TOOL]))
    assert text == "Hi" and done.tool_calls == [ToolCall("t1", "add", {"a": 2})]
    assert (done.input_tokens, done.output_tokens, done.stop) == (15, 7, "tool_use")
    req, body = sent[0]
    assert req.headers["x-api-key"] == "KEY" and req.headers["anthropic-version"]
    assert body["system"] == "SYS" and "temperature" not in body and body["tools"][0]["input_schema"]
    assert body["messages"][0]["content"][0]["source"]["data"] == "QQ=="
    # The next turn returns signed blocks unchanged and puts both tool results in one user message.
    msgs = [Msg("user", "q"), Msg("assistant", "Hi", tool_calls=done.tool_calls, raw=done.raw), Msg("tool", "2", tool_call_id="t1"), Msg("tool", "3", tool_call_id="t2")]
    await collect(a, ChatRequest("m", msgs))
    m = sent[1][1]["messages"]
    assert m[1]["content"][0]["signature"] == "SIG" and m[1]["content"][2]["input"] == {"a": 2}
    assert len(m) == 3 and len(m[2]["content"]) == 2


async def test_gemini_wire_format():
    sent = []
    events = [{"candidates": [{"content": {"parts": [{"text": "Hel"}]}}]},
              {"candidates": [{"content": {"parts": [{"text": "lo"}, {"functionCall": {"name": "add", "args": {"a": 1}}, "thoughtSignature": "S"}]}, "finishReason": "STOP"}],
               "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 3, "thoughtsTokenCount": 2}}]
    a = GeminiAdapter("https://x", "KEY", transport=capture(events, sent))
    text, done = await collect(a, ChatRequest("gem", [Msg("user", "q")], "SYS", [TOOL], 100))
    assert text == "Hello" and done.tool_calls[0].args == {"a": 1} and (done.input_tokens, done.output_tokens) == (4, 5)
    req, body = sent[0]
    assert "KEY" not in str(req.url) and req.headers["x-goog-api-key"] == "KEY"
    assert body["systemInstruction"]["parts"][0]["text"] == "SYS" and body["generationConfig"]["maxOutputTokens"] == 100
    await collect(a, ChatRequest("gem", [Msg("user", "q"), Msg("assistant", raw=done.raw), Msg("tool", "2", tool_name="add")]))
    c = sent[1][1]["contents"]
    assert any(p.get("thoughtSignature") == "S" for p in c[1]["parts"]) and c[2]["parts"][0]["functionResponse"]["name"] == "add"


async def test_openai_uses_current_token_field():
    sent = []
    a = OpenAIAdapter("https://x/v1", "KEY", transport=capture([{"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}], sent))
    text, done = await collect(a, ChatRequest("m", [Msg("user", "q")]))
    assert text == "ok" and isinstance(done, Completion)
    assert "max_completion_tokens" in sent[0][1] and "max_tokens" not in sent[0][1]


async def test_auth_error_hides_key():
    a = OpenAIAdapter("https://x", "K", transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"error": {"message": "bad key sk-abc"}})))
    with pytest.raises(ProviderError) as e:
        await collect(a, ChatRequest("m", [Msg("user", "q")]))
    assert "sk-abc" not in e.value.message and not e.value.retryable


async def test_key_never_leaves_the_server(admin, provider_url):
    p = await admin.add_provider(f"{provider_url}/v1", key="sk-very-secret-9876")
    text = (await admin.get("/providers")).text + json.dumps(p) + (await admin.get("/models")).text
    assert "very-secret" not in text and p["key_hint"] == "…9876"
    from sqlalchemy import text as sql

    from hyb.db import session
    async with session() as db:
        assert "very-secret" not in str((await db.execute(sql("select * from providers"))).all())
    # A new address drops the key, so it cannot be sent to another server by editing the provider.
    r = await admin.patch(f"/providers/{p['id']}", json={"base_url": "http://127.0.0.1:1/v1"})
    assert r.json()["has_key"] is False


async def test_connection_test_is_real(admin, provider_url):
    good = await admin.add_provider(f"{provider_url}/v1")
    r = (await admin.post(f"/providers/{good['id']}/test")).json()
    assert r["ok"] and {"id": "scripted-chat"} in r["models"]
    bad = await admin.add_provider("http://127.0.0.1:1/v1", name="Bad")
    r = (await admin.post(f"/providers/{bad['id']}/test")).json()
    assert not r["ok"] and "reach" in r["message"]
    m = await admin.add_model(good["id"])
    assert (await admin.post(f"/models/{m['id']}/test")).json()["ok"]


async def test_only_admins_may_use_private_addresses(other):
    r = await other.post("/providers", json={"kind": "openai_compatible", "name": "x", "base_url": "http://169.254.169.254/v1"})
    assert r.json()["error"]["code"] == "private_address"
    assert (await other.post("/providers", json={"kind": "ollama", "name": "x"})).json()["error"]["code"] == "private_address"


async def test_retry_then_fallback(admin, provider_url):
    p = await admin.add_provider(f"{provider_url}/v1")
    await admin.add_model(p["id"], "always-500", priority=1)
    await admin.add_model(p["id"], "scripted-chat", priority=2)
    _, ev = await admin.chat("hello")
    assert ev[-1]["type"] == "done" and ev[-1]["message"]["meta"]["model"].endswith("scripted-chat")
    assert fake_provider.CALLS["always-500"] == 2  # first attempt and one retry
    u = (await admin.get("/usage")).json()
    assert u["total"]["errors"] == 2 and u["total"]["calls"] == 3


async def test_no_fallback_to_incapable_model(admin, provider_url):
    from hyb.providers.router import candidates
    p = await admin.add_provider(f"{provider_url}/v1")
    m = await admin.add_model(p["id"], "text-only", ["chat"])
    uid = (await admin.get("/me")).json()["id"]
    with pytest.raises(NoModel):
        await candidates(uid, {"chat", "vision"})
    import uuid
    await admin.add_model(p["id"], "sees", ["chat", "vision"])
    with pytest.raises(NoModel):  # an explicit choice is never replaced silently
        await candidates(uid, {"chat", "vision"}, uuid.UUID(m["id"]))
