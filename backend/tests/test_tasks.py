import asyncio
import uuid
import zipfile

import pytest

from hyb import isolate
from hyb.agents.engine import validate_graph
from hyb.errors import AppError, ToolError
from hyb.tools.builtin import calc

from .conftest import work


async def run(c, objective, files=(), **kw):
    r = await c.post("/tasks", json={"objective": objective, "file_ids": [f["id"] for f in files], **kw})
    assert r.status_code == 201, r.text
    await work()
    return (await c.get(f"/tasks/{r.json()['id']}")).json()


async def trace(c, t, type_=None):
    ev = (await c.get(f"/tasks/{t['id']}/trace")).json()
    return [e for e in ev if type_ in (None, e["type"])]


def test_graph_validation():
    validate_graph([("a", []), ("b", ["a"]), ("c", ["a", "b"])])
    for bad in ([("a", ["b"]), ("b", ["a"])], [("a", ["zzz"])], [("a", []), ("a", [])]):
        with pytest.raises(AppError):
            validate_graph(bad)


def test_calculator():
    assert calc("(1250 - 980) / 980 * 100") == pytest.approx(27.551, abs=0.001)
    for bad in ("__import__('os')", "9**9**9", "1/0", "(1).real", "a", "'a'*9", "max(1,2,key=3)"):
        with pytest.raises(ToolError):
            calc(bad)


async def test_simple_task_uses_one_specialist(ready, media):
    f = await ready.upload("report.pdf", (media / "report.pdf").read_bytes())
    t = await run(ready, "What is the hotel cost limit?", [f])
    assert t["status"] == "succeeded", t["error"]
    assert [s["agent"] for s in t["steps"]] == ["document"] and "140 euro" in t["result"]
    assert t["citations"][0]["page"] == 3 and "[99]" not in t["result"]
    assert t["usage"]["calls"] >= 5 and t["usage"]["cost_estimate"] > 0
    assert [e["data"]["phase"] for e in await trace(ready, t, "phase")][-3:] == ["running", "reviewing", "writing"]


async def test_many_specialists_with_real_tools(ready, media):
    files = [await ready.upload(n, (media / n).read_bytes()) for n in ("contract.docx", "sales.csv", "red.png", "blue.jpg", "clip.mp4", "speech.wav")]
    t = await run(ready, "plan: what is the notice period and how are sales?", files)
    assert t["status"] == "succeeded", (t["error"], [(s["key"], s["error"]) for s in t["steps"]])
    by = {s["agent"]: s for s in t["steps"][:-1]}
    assert set(by) == {"document", "data", "vision", "video", "audio"} and t["steps"][-1]["key"] == "combine"
    assert "ninety days" in by["document"]["output"]["report"]
    assert "red, blue" in by["vision"]["output"]["report"] or "blue, red" in by["vision"]["output"]["report"]
    assert by["audio"]["sources"] == 1  # only its own evidence, although others ran at the same time
    assert t["artifacts"][0]["name"] == "Sales by region.png"
    png = await ready.get(f"/files/{t['artifacts'][0]['id']}/content")
    assert png.content.startswith(b"\x89PNG") and len(png.content) > 5000
    # Independent steps overlapped in time, and the last one waited for them.
    firsts = t["steps"][:-1]
    assert sorted(s["started_at"] for s in firsts)[3] < min(s["finished_at"] for s in firsts)  # four run at once
    assert t["steps"][-1]["started_at"] >= max(s["finished_at"] for s in firsts)
    tools = {e["data"]["tool"] for e in await trace(ready, t, "tool") if e["data"]["status"] == "ok"}
    assert {"data_profile", "data_chart", "image_analyze", "video_look", "media_timeline", "knowledge_search"} <= tools


async def test_circular_plan_is_repaired(ready):
    f = await ready.upload("a.txt", b"Some facts about badplan.")
    t = await run(ready, "plan badplan", [f])
    assert t["status"] == "succeeded" and "circle" in (await trace(ready, t, "plan_rejected"))[0]["data"]["message"]


async def test_reviewer_sends_step_back_once(ready):
    f = await ready.upload("a.txt", b"The needsredo figure is 12.")
    t = await run(ready, "needsredo figure", [f])
    assert t["status"] == "succeeded" and t["steps"][0]["revised"] and "total is now included" in t["result"]
    assert len(await trace(ready, t, "review")) == 1


async def test_iteration_and_token_limits(ready):
    f = await ready.upload("a.txt", b"text")
    t = await run(ready, "loopforever", [f], limits={"max_iterations": 3}, review=False)
    assert t["status"] == "succeeded"  # the last turn offers only submit_result
    assert t["steps"][0]["output"]["iterations"] == 3
    t = await run(ready, "loopforever again", [f], limits={"max_tokens": 1500})
    assert t["status"] == "failed" and "tokens" in t["error"]


async def test_limits_cannot_exceed_the_server(ready):
    t = (await ready.post("/tasks", json={"objective": "abc", "limits": {"max_tokens": 10**12, "max_cost": 1e9}})).json()
    from hyb.config import get_settings
    assert t["limits"]["max_tokens"] == get_settings().max_task_tokens and t["limits"]["max_cost"] == get_settings().max_task_cost


async def test_research_needs_permission_and_cites_web(ready):
    t = await run(ready, "research example domains")
    assert all(s["agent"] != "research" for s in t["steps"])
    t = await run(ready, "research example domains", allow_web=True)
    assert t["steps"][0]["agent"] == "research" and t["citations"][0]["url"] == "http://example.com/"


async def test_agent_cannot_open_invented_address(ready):
    t = await run(ready, "research injected page", allow_web=True)
    e = (await trace(ready, t, "tool"))[0]["data"]
    assert e["tool"] == "web_fetch" and e["status"] == "tool_denied"
    assert any(a["action"] == "tool.web_fetch" for a in (await ready.get("/admin/audit")).json())


async def test_fetch_blocks_internal_addresses(provider_url):
    from hyb.tools import web
    for url in (provider_url, "http://169.254.169.254/latest", "http://[::1]/", "http://localhost/", "file:///etc/passwd", "http://a:b@example.com/"):
        with pytest.raises(AppError):
            await web.fetch(url)


async def test_code_runs_only_with_permission(ready, tmp_path):
    if not isolate.code_execution_enabled():
        pytest.skip("no sandbox on this host")
    with zipfile.ZipFile(tmp_path / "p.zip", "w") as z:
        z.writestr("app/main.py", "print('hi')\n")
    f = await ready.upload("proj.zip", (tmp_path / "p.zip").read_bytes())
    t = await run(ready, "look at the code", [f])
    assert {e["data"]["tool"] for e in await trace(ready, t, "tool")} == {"code_tree"}
    t = await run(ready, "look at the code", [f], allow_code=True)
    assert {e["data"]["tool"] for e in await trace(ready, t, "tool")} == {"code_tree", "code_run"}
    assert t["artifacts"][0]["name"] == "hello.txt"
    assert (await ready.get(f"/files/{t['artifacts'][0]['id']}/content")).text == "made in the sandbox"


@pytest.mark.parametrize("code", ["open('/etc/passwd')", "import socket; socket.create_connection(('1.1.1.1', 80), 2)", "while True: pass", "x = 'a' * 4 * 10**9",
                                  "import os\nwhile True: os.fork()", "open('/usr/x', 'w')", "import hyb.config"])
async def test_sandbox_blocks(code):
    from hyb.storage import workspace
    if not isolate.code_execution_enabled():
        pytest.skip("no sandbox on this host")
    with workspace() as w:
        r = await isolate.run_code(code, w)
    assert r.code != 0 or r.timed_out


async def test_sandbox_symlink_is_not_followed(ready):
    from hyb.providers.router import CallContext
    from hyb.sources import SourceBook
    from hyb.tools.builtin import RunArgs, code_run
    from hyb.tools.registry import ToolContext
    if not isolate.code_execution_enabled():
        pytest.skip("no sandbox on this host")
    uid = uuid.UUID((await ready.get("/me")).json()["id"])
    ctx = ToolContext(uid, None, None, [], None, {"code"}, SourceBook(), CallContext(uid, "t"))
    await code_run(ctx, RunArgs(code="import os; os.symlink('/etc/shadow', 'out/a.txt')"))
    assert ctx.artifacts == []


@pytest.mark.parametrize("sql", ["DROP TABLE data", "SELECT * FROM read_csv('/etc/passwd')", "SELECT 1; SELECT 2", "COPY data TO '/tmp/x'", "INSTALL httpfs", "SET enable_external_access=true",
                                 "SELECT * FROM sys", "PRAGMA database_list"])
async def test_sql_is_restricted(media, sql):
    p = media / "sales.csv"
    with pytest.raises(ToolError):
        await isolate.run_worker("query", {"path": str(p), "fmt": "csv", "sql": sql}, files=[p])


async def test_data_profile_finds_the_outlier(media):
    p = media / "sales.csv"
    r = await isolate.run_worker("profile", {"path": str(p), "fmt": "csv"}, files=[p])
    sales = next(c for c in r["data"]["columns"] if c["name"] == "sales")
    assert sales["outliers"]["count"] == 1 and sales["outliers"]["examples"][0]["value"] == 9000


async def test_cancel_queued_and_running(ready):
    t = (await ready.post("/tasks", json={"objective": "abc def"})).json()
    assert (await ready.post(f"/tasks/{t['id']}/cancel")).json()["status"] == "cancelled"
    await work()
    assert (await ready.get(f"/tasks/{t['id']}")).json()["usage"]["calls"] == 0
    assert (await ready.post(f"/tasks/{t['id']}/retry")).status_code == 202
    await work()
    assert (await ready.get(f"/tasks/{t['id']}")).json()["status"] == "succeeded"


async def test_retry_runs_only_missing_steps(ready, media, provider_url):
    f = await ready.upload("sales.csv", (media / "sales.csv").read_bytes())
    g = {"nodes": [{"id": "profile", "type": "tool", "title": "Profile", "tool": "data_profile", "args": {"file_id": f["id"]}},
                   {"id": "bad", "type": "tool", "title": "Query", "tool": "data_query", "args": {"file_id": f["id"], "sql": "SELECT nope FROM data"}, "depends_on": ["profile"]},
                   {"id": "end", "type": "output", "title": "End", "template": "{{bad}}", "depends_on": ["bad"]}]}
    w = (await ready.post("/workflows", json={"name": "W", "graph": g})).json()
    t = (await ready.post(f"/workflows/{w['id']}/run", json={"file_ids": [f["id"]]})).json()
    await work()
    a = (await ready.get(f"/tasks/{t['id']}")).json()
    assert a["status"] == "failed" and [s["status"] for s in a["steps"]] == ["succeeded", "failed", "skipped"] and "nope" in a["error"]
    await ready.post(f"/tasks/{t['id']}/retry")
    await work()
    b = (await ready.get(f"/tasks/{t['id']}")).json()
    assert b["steps"][0]["finished_at"] == a["steps"][0]["finished_at"] and b["steps"][1]["finished_at"] != a["steps"][1]["finished_at"]


async def test_workflow_condition_picks_one_branch(ready):
    g = {"inputs": [{"name": "amount", "label": "Amount"}],
         "nodes": [{"id": "check", "type": "condition", "title": "Large?", "condition": {"left": "{{input.amount}}", "op": "gt", "right": "1000"}},
                   {"id": "big", "type": "output", "title": "Big", "template": "Needs approval: {{input.amount}}", "run_if": {"step": "check", "is": True}},
                   {"id": "small", "type": "output", "title": "Small", "template": "Fine", "run_if": {"step": "check", "is": False}}]}
    w = (await ready.post("/workflows", json={"name": "Approve", "graph": g})).json()
    assert (await ready.post(f"/workflows/{w['id']}/run", json={})).json()["error"]["code"] == "missing_input"
    for amount, want in (("5000", "Needs approval: 5000"), ("10", "Fine")):
        t = (await ready.post(f"/workflows/{w['id']}/run", json={"inputs": {"amount": amount}})).json()
        await work()
        t = (await ready.get(f"/tasks/{t['id']}")).json()
        assert t["status"] == "succeeded" and t["result"] == want and sum(s["status"] == "skipped" for s in t["steps"]) == 1
    assert (await ready.get("/tasks", params={"workflow_id": w["id"]})).json()["total"] == 2


@pytest.mark.parametrize("nodes", [
    [{"id": "a", "type": "agent", "title": "A"}], [{"id": "a", "type": "tool", "title": "A", "tool": "rm"}],
    [{"id": "a", "type": "output", "title": "A", "depends_on": ["a"]}], [{"id": "a", "type": "agent", "title": "A", "agent": "ghost", "instruction": "x"}],
    [{"id": "a", "type": "output", "title": "A"}, {"id": "b", "type": "output", "title": "B", "run_if": {"step": "a", "is": True}}]])
async def test_invalid_workflows_are_refused(ready, nodes):
    assert (await ready.post("/workflows", json={"name": "X", "graph": {"nodes": nodes}})).status_code == 422


async def test_custom_agent_cannot_gain_tools(ready):
    base = {"key": "legal", "base": "document", "name": "Legal", "instructions": "Quote clauses."}
    assert (await ready.post("/agents", json={**base, "tools": ["code_run"]})).json()["error"]["code"] == "tool_not_allowed"
    assert (await ready.post("/agents", json={**base, "tools": ["knowledge_search"]})).status_code == 201
    t = (await ready.post("/agents/legal/test", json={"prompt": "Say something"})).json()
    await work()
    t = (await ready.get(f"/tasks/{t['id']}")).json()
    assert t["status"] == "succeeded" and t["steps"][0]["agent"] == "legal"
    from devtools import fake_provider
    assert any("Quote clauses." in str(s["body"]["messages"][0]) and "You are the Legal of" in str(s["body"]) for s in fake_provider.SEEN)


async def test_idempotency_key(ready):
    ids = {(await ready.post("/tasks", json={"objective": "same"}, headers={"idempotency-key": "k1"})).json()["id"] for _ in range(3)}
    assert len(ids) == 1


async def test_event_stream_ends(ready):
    t = await run(ready, "hello task")
    async with ready.stream("GET", f"/tasks/{t['id']}/events") as r:
        text = "".join([x async for x in r.aiter_text()])
    assert '"type": "plan"' in text and '"type": "end"' in text


async def test_crashed_worker_is_replaced_and_steps_are_kept(ready, monkeypatch):
    """Kill the first worker inside the second step, let the lease expire, and check that step one is not repeated."""
    from sqlalchemy import text

    from hyb import jobs
    from hyb.agents import engine
    from hyb.db import session
    g = {"nodes": [{"id": "one", "type": "tool", "title": "One", "tool": "calculator", "args": {"expression": "6*7"}},
                   {"id": "two", "type": "output", "title": "Two", "template": "{{one}}", "depends_on": ["one"]}]}
    w = (await ready.post("/workflows", json={"name": "Crash", "graph": g})).json()
    t = (await ready.post(f"/workflows/{w['id']}/run", json={})).json()
    original = engine.Run.run_step
    started = asyncio.Event()

    async def hang(self, s, by_key):
        if s.key == "two":
            started.set()
            await asyncio.sleep(3600)
        await original(self, s, by_key)
    monkeypatch.setattr(engine.Run, "run_step", hang)
    job = await jobs.claim("dead-worker")
    victim = asyncio.create_task(engine.run_task(job.subject_id))
    await asyncio.wait_for(started.wait(), 20)
    victim.cancel()
    await asyncio.gather(victim, return_exceptions=True)
    monkeypatch.undo()
    before = (await ready.get(f"/tasks/{t['id']}")).json()
    assert [s["status"] for s in before["steps"]] == ["succeeded", "running"]
    assert await jobs.claim("other") is None  # still leased
    async with session() as db:
        await db.execute(text("update jobs set lease_until = now() - interval '1 second'"))
        await db.commit()
    await work()
    after = (await ready.get(f"/tasks/{t['id']}")).json()
    assert after["status"] == "succeeded" and after["result"] == "6*7 = 42"
    assert after["steps"][0]["finished_at"] == before["steps"][0]["finished_at"]
    assert not await jobs.heartbeat(job.id, "dead-worker")


async def test_users_cannot_reach_each_other(ready, other):
    """Every route with an id, called by the wrong user."""
    f = await ready.upload("secret.txt", b"The launch code is walrus.")
    c = (await ready.post("/collections", json={"name": "C"})).json()
    m = (await ready.post("/memories", json={"content": "secret walrus"})).json()
    w = (await ready.post("/workflows", json={"name": "W", "graph": {"nodes": [{"id": "a", "type": "output", "title": "A", "template": "x"}]}})).json()
    conv, _ = await ready.chat("walrus")
    t = await run(ready, "walrus", [f])
    p = (await ready.get("/providers")).json()[0]
    model = (await ready.get("/models")).json()[0]
    calls = [("GET", f"/files/{f['id']}"), ("GET", f"/files/{f['id']}/content"), ("GET", f"/files/{f['id']}/segments"), ("DELETE", f"/files/{f['id']}"), ("POST", f"/files/{f['id']}/reindex"),
             ("PATCH", f"/files/{f['id']}"), ("DELETE", f"/collections/{c['id']}"), ("DELETE", f"/memories/{m['id']}"), ("GET", f"/workflows/{w['id']}"), ("DELETE", f"/workflows/{w['id']}"),
             ("POST", f"/workflows/{w['id']}/run"), ("GET", f"/conversations/{conv}"), ("DELETE", f"/conversations/{conv}"), ("GET", f"/conversations/{conv}/export"),
             ("POST", f"/conversations/{conv}/regenerate"), ("GET", f"/tasks/{t['id']}"), ("GET", f"/tasks/{t['id']}/trace"), ("GET", f"/tasks/{t['id']}/events"), ("GET", f"/tasks/{t['id']}/export"),
             ("POST", f"/tasks/{t['id']}/retry"), ("POST", f"/tasks/{t['id']}/cancel"), ("DELETE", f"/tasks/{t['id']}"), ("PATCH", f"/providers/{p['id']}"), ("DELETE", f"/providers/{p['id']}"),
             ("POST", f"/providers/{p['id']}/test"), ("DELETE", f"/models/{model['id']}"), ("POST", f"/models/{model['id']}/test")]
    for method, path in calls:
        r = await other.request(method, path, json={} if method in ("POST", "PATCH", "PUT") else None)
        assert r.status_code == 404, (method, path, r.status_code)
    assert (await other.post("/search", json={"query": "walrus"})).json() == []
    assert (await other.post("/tasks", json={"objective": "walrus", "file_ids": [f["id"]]})).status_code == 404
    assert (await other.post("/conversations", json={"collection_ids": [c["id"]]})).status_code == 404
    for path in ("/files", "/conversations", "/tasks"):
        assert (await other.get(path)).json()["total"] == 0
    assert (await other.get("/memories")).json() == [] and (await other.get("/models")).json() == []
