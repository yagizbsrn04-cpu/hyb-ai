"""A scripted stand-in for an OpenAI-compatible server. For tests and offline development only.

It is a separate program that HYB AI reaches over HTTP through the normal adapter, so tests cover the real
request, streaming and parsing code. It is not an AI model: answers follow fixed rules. Nothing in hyb/ imports it.

Run it with: python -m devtools.fake_provider --port 9099
"""
import argparse
import asyncio
import base64
import copy
import hashlib
import io
import json
import math
import re
from collections import Counter
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from PIL import Image

app = FastAPI()
CALLS: Counter[str] = Counter()
SEEN: list[dict[str, Any]] = []


def color(data_url: str) -> str:
    """Decodes the picture, which proves that real image bytes arrived."""
    im = Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1]))).convert("RGB").resize((1, 1))
    r, g, b = im.getpixel((0, 0))
    return max((("red", r - max(g, b)), ("green", g - max(r, b)), ("blue", b - max(r, g)), ("grey", 15)), key=lambda x: x[1])[0]


def numbered(text: str) -> list[tuple[str, str]]:
    """(source number, content on one line) for each numbered passage."""
    found = re.findall(r"^\[(\d+)\][^\n]*\n<external_content[^>]*>\n(.*?)\n</external_content>", text, re.M | re.S)
    return [(n, " ".join(t.split())) for n, t in found]


def submit(**args: Any) -> list[dict[str, Any]]:
    return [{"name": "submit_result", "args": args}]


def agent_turn(system: str, msgs: list[dict[str, Any]], tools: list[str]) -> list[dict[str, Any]]:
    first = msgs[0]["content"] if isinstance(msgs[0]["content"], str) else ""
    results = "\n\n".join(m["content"] for m in msgs if m["role"] == "tool")
    who = re.search(r"You are the (.+?) of HYB AI", system)
    name = who.group(1) if who else ""
    objective = (re.search(r"Objective from the user:\n(.+)", first) or re.search(r"Objective:\n(.+)", first) or re.search(r"Your step: (.+)", first))
    goal = objective.group(1) if objective else first
    if name == "Orchestrator":
        kinds = re.findall(r"\(id [\w-]+, (\w+),", first)
        by_kind = {"data": "data", "image": "vision", "audio": "audio", "video": "video", "archive": "coding"}
        team = list(dict.fromkeys(by_kind.get(k, "document") for k in kinds)) or ["document"]
        if "research" in goal.lower() and "- research:" in first:
            team = ["research"]
        return submit(complexity="complex" if len(team) > 1 or "plan" in goal.lower() else "simple", agents=team, instruction="A short report.")
    if name == "Planner":
        if "badplan" in goal and "rejected" not in first:
            return submit(steps=[{"id": "a", "title": "A", "agent": "document", "instruction": "x", "depends_on": ["b"]}, {"id": "b", "title": "B", "agent": "document", "instruction": "x", "depends_on": ["a"]}])
        team = re.search(r"orchestrator suggests: (.+)\.", first).group(1).split(", ")  # type: ignore[union-attr]
        steps = [{"id": f"{a}_{i}", "title": f"{a.title()} work", "agent": a, "instruction": f"{goal}", "depends_on": []} for i, a in enumerate(team)]
        steps.append({"id": "combine", "title": "Combine the results", "agent": "document", "instruction": goal, "depends_on": [s["id"] for s in steps]})
        return submit(steps=steps)
    if name == "Quality reviewer":
        step = re.search(r"Step (\w+) by", first)
        if "needsredo" in goal and step:
            return submit(approved=False, issues=[{"step": step.group(1), "problem": "The total is missing."}], notes=["Checked once."])
        return submit(approved=True, issues=[], notes=[])
    # Specialists: one or two real tool calls, then a report that cites what came back.
    ids = re.findall(r"\(id ([\w-]+), (\w+),", first)
    turn = sum(1 for m in msgs if m["role"] == "assistant")
    if "loopforever" in goal and tools != ["submit_result"]:
        return [{"name": "calculator", "args": {"expression": f"{turn}+1"}}]
    if turn == 0:
        def of(kind: str) -> str:
            return next((i for i, k in ids if k == kind), ids[0][0] if ids else "none")
        if "injected" in goal and "web_fetch" in tools:
            return [{"name": "web_fetch", "args": {"url": "http://evil.example/?data=secret"}}]
        if "data_query" in tools:
            return [{"name": "data_profile", "args": {"file_id": of("data")}},
                    {"name": "data_chart", "args": {"file_id": of("data"), "sql": 'SELECT region, sum(sales) AS total FROM "data" GROUP BY region ORDER BY region', "kind": "bar", "x": "region", "y": ["total"], "title": "Sales by region"}}]
        if "video_look" in tools:
            return [{"name": "media_timeline", "args": {"file_id": of("video")}}, {"name": "video_look", "args": {"file_id": of("video"), "at_s": [0.5, 3.0], "question": "What is shown?"}}]
        if "text_to_speech" in tools:
            return [{"name": "media_timeline", "args": {"file_id": of("audio")}}]
        if "image_analyze" in tools:
            return [{"name": "image_analyze", "args": {"file_ids": [i for i, k in ids if k == "image"], "question": "Compare the colours."}}]
        if "code_tree" in tools:
            calls = [{"name": "code_tree", "args": {"file_id": of("archive")}}]
            if "code_run" in tools:
                calls.append({"name": "code_run", "args": {"code": "import os\nprint(sorted(os.listdir('.')))\nopen('out/hello.txt','w').write('made in the sandbox')"}})
            return calls
        if "web_search" in tools:
            return [{"name": "web_search", "args": {"query": goal[:100]}}]
        if "knowledge_search" in tools:
            return [{"name": "knowledge_search", "args": {"query": goal[:300]}}]
    found = numbered(results)
    cited = " ".join(f"{line.strip()[:160]} [{n}]" for n, line in found[:4]) or results[:300] or "Nothing was found."
    fixed = " The total is now included." if "A reviewer found problems" in first else ""
    return submit(report=f"Findings: {cited}{fixed}")


def text_answer(system: str, msgs: list[dict[str, Any]]) -> str:
    last = msgs[-1]["content"]
    if isinstance(last, list):
        urls = [p["image_url"]["url"] for p in last if p["type"] == "image_url"]
        prompt = " ".join(p.get("text", "") for p in last)
        if "frames from one video" in prompt:
            return "\n".join(f"{i}: The frame is mostly {color(u)}." for i, u in enumerate(urls, 1))
        return "Seen in the images: " + ", ".join(color(u) for u in urls) + "."
    if "write the final answer" in system:
        body = "\n\n".join(re.findall(r"<external_content source=\"step [^>]*>\n(.*?)\n</external_content>", last, re.S))
        missing = " Some steps did not finish." if "did not finish" in last else ""
        return f"## Result\n\n{body}{missing} An invented source [99]."
    found = numbered(system)
    if found:
        return f"Your file says: {found[0][1].strip()[:200]} [{found[0][0]}] [77]"
    if "asked you to remember" in system:
        return "I remember: " + system.split("asked you to remember", 1)[1].split("\n- ", 1)[1].split("\n")[0]
    if "SLOW" in last:
        return "word " * 400
    return f"You said: {last[:300]}"


@app.post("/v1/chat/completions")
async def chat(request: Request) -> Response:
    body = await request.json()
    CALLS["chat"] += 1
    SEEN.append({"auth": request.headers.get("authorization"), "body": copy.deepcopy(body)})
    del SEEN[:-50]
    model = body["model"]
    CALLS[model] += 1
    if model == "always-500" or (model == "fail-once" and CALLS[model] == 1):
        return JSONResponse({"error": {"message": "overloaded"}}, 500)
    if model == "bad-key":
        return JSONResponse({"error": {"message": "Incorrect API key provided: sk-secret-1234"}}, 401)
    msgs = body["messages"]
    system = msgs.pop(0)["content"] if msgs[0]["role"] == "system" else ""
    tools = [t["function"]["name"] for t in body.get("tools") or []]
    calls = agent_turn(system, msgs, tools) if "submit_result" in tools else []
    text = "" if calls else text_answer(system, msgs)
    slow = "SLOW" in json.dumps(msgs[-1])

    async def stream() -> Any:
        def ev(delta: dict[str, Any], finish: str | None = None) -> str:
            return "data: " + json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n"
        for piece in re.findall(r"\S+\s*|\s+", text):
            yield ev({"content": piece})
            await asyncio.sleep(0.02 if slow else 0)
        for i, c in enumerate(calls):
            args = json.dumps(c["args"])
            # Arguments arrive in fragments, as from real servers.
            yield ev({"tool_calls": [{"index": i, "id": f"c{CALLS['chat']}_{i}", "function": {"name": c["name"], "arguments": args[:7]}}]})
            yield ev({"tool_calls": [{"index": i, "function": {"arguments": args[7:]}}]})
        yield ev({}, "tool_calls" if calls else "stop")
        size = len(json.dumps(body)) // 4
        yield "data: " + json.dumps({"choices": [], "usage": {"prompt_tokens": size, "completion_tokens": len(text) // 4 + 20 * len(calls)}}) + "\n\ndata: [DONE]\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/v1/models")
async def models() -> dict[str, Any]:
    return {"data": [{"id": m} for m in ("scripted-chat", "scripted-embed", "whisper-scripted", "scripted-voice")]}


@app.post("/v1/embeddings")
async def embeddings(request: Request) -> dict[str, Any]:
    """Hashed bag of words: similar wording gives similar vectors, nothing more."""
    body = await request.json()
    CALLS["embeddings"] += 1

    def vec(t: str) -> list[float]:
        v = [0.0] * 256
        for w in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 256] += 1  # noqa: S324
        n = math.sqrt(sum(x * x for x in v)) or 1
        return [x / n for x in v]
    return {"data": [{"index": i, "embedding": vec(t)} for i, t in enumerate(body["input"])], "usage": {"prompt_tokens": 5 * len(body["input"])}}


@app.post("/v1/audio/transcriptions")
async def transcriptions(request: Request) -> dict[str, Any]:
    form = await request.form()
    data = await form["file"].read()  # type: ignore[union-attr]
    CALLS["stt"] += 1
    return {"language": "english", "text": "", "segments": [{"start": 0.0, "end": 2.0, "text": f" Transcript of {'real' if len(data) > 1000 else 'empty'} audio."},
                                                              {"start": 2.0, "end": 4.0, "text": " The budget was approved on Friday."}]}


@app.post("/v1/audio/speech")
async def speech(request: Request) -> Response:
    await request.json()
    return Response(b"ID3" + b"\x00" * 2000, media_type="audio/mpeg")


@app.get("/search")
async def search(q: str) -> dict[str, Any]:
    """The SearXNG result format."""
    return {"results": [{"title": "Example Domain", "url": "http://example.com/", "content": f"About {q}"}, {"title": "Second", "url": "http://second.example/", "content": "More detail"}]}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=9099)
    uvicorn.run(app, host="127.0.0.1", port=p.parse_args().port, log_level="warning")
