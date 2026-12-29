"""Starts the real server as a separate program, kills it without warning, and starts it again."""
import asyncio
import os
import signal
import socket
import subprocess
import sys

import httpx
from sqlalchemy import text

from hyb.db import session

from .conftest import PASSWORD, H


def start(port, data):
    env = {**os.environ, "HYB_EMBEDDED_WORKER": "true", "HYB_DATA_DIR": str(data), "HYB_JOB_LEASE_SECONDS": "4"}
    return subprocess.Popen([sys.executable, "-m", "uvicorn", "hyb.main:app", "--port", str(port), "--log-level", "error"], env=env, start_new_session=True)


async def until(check, seconds=40):
    for _ in range(seconds * 5):
        try:
            if v := await check():
                return v
        except httpx.HTTPError:
            pass
        await asyncio.sleep(0.2)
    raise AssertionError("timed out")


async def test_kill_and_restart(app, provider_url, tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}/api/v1", headers=H, timeout=30) as c:
        async def alive():
            return (await c.get("/status")).status_code == 200
        proc = start(port, tmp_path)
        try:
            await until(alive)
            assert (await c.post("/auth/register", json={"email": "r@example.com", "password": PASSWORD})).status_code == 201
            p = (await c.post("/providers", json={"kind": "openai_compatible", "name": "F", "base_url": f"{provider_url}/v1", "api_key": "k" * 20})).json()
            await c.post("/models", json={"provider_id": p["id"], "model": "scripted-chat", "capabilities": ["chat", "tools"]})
            f = (await c.post("/files", files={"file": ("a.txt", b"Persistent walrus facts.")})).json()
            t = (await c.post("/tasks", json={"objective": "loopforever walrus", "file_ids": [f["id"]]})).json()

            async def running():
                async with session() as db:
                    return await db.scalar(text("select count(*) from task_steps where status = 'running'"))
            await until(running)
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            proc = start(port, tmp_path)
            await until(alive)
            assert (await c.get("/me")).json()["email"] == "r@example.com"  # the session survives
            assert (await c.get(f"/files/{f['id']}/content")).text == "Persistent walrus facts."

            async def done():
                x = (await c.get(f"/tasks/{t['id']}")).json()
                return x if x["status"] == "succeeded" else None
            assert (await until(done))["result"]
            async with session() as db:
                assert await db.scalar(text("select attempts from jobs where type = 'run_task'")) == 2
        finally:
            proc.send_signal(signal.SIGTERM)
            assert proc.wait(20) in (0, -signal.SIGTERM)  # uvicorn repeats the signal after an orderly stop
