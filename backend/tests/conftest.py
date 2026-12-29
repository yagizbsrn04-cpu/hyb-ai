import asyncio
import os
import socket
import threading
import time
from pathlib import Path

os.environ.setdefault("HYB_DATABASE_URL", "postgresql+asyncpg://hyb:hyb@localhost:5432/hyb_test")
os.environ |= {"HYB_ENV": "test", "HYB_SECRET_KEY": "test-secret-key-that-is-long-enough-123", "HYB_AUTH_RATE_LIMIT_PER_MINUTE": "1000",
               "HYB_RATE_LIMIT_PER_MINUTE": "100000", "HYB_LOG_LEVEL": "ERROR", "HYB_SANDBOX_SECONDS": "5"}

import httpx
import pytest
import pytest_asyncio
import uvicorn
from sqlalchemy import text

from devtools import fake_provider
from hyb.config import get_settings
from hyb.db import engine, session
from hyb.main import create_app
from hyb.models import Base
from hyb.worker import Worker

H = {"x-hyb-client": "test"}
PASSWORD = "correct horse battery"


@pytest.fixture(scope="session")
def provider_url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(fake_provider.app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def app(tmp_path_factory):
    get_settings().data_dir = tmp_path_factory.mktemp("data")
    async with engine().begin() as c:
        await c.execute(text("create extension if not exists vector"))
        await c.run_sync(Base.metadata.drop_all)
        await c.run_sync(Base.metadata.create_all)
    return create_app()


@pytest_asyncio.fixture(autouse=True, loop_scope="session")
async def clean(app):
    fake_provider.CALLS.clear()
    fake_provider.SEEN.clear()
    async with session() as db:
        names = ", ".join(f'"{t}"' for t in Base.metadata.tables)
        await db.execute(text(f"truncate {names} cascade"))
        await db.commit()
    yield


class Client(httpx.AsyncClient):
    async def add_provider(self, url: str, kind="openai_compatible", key="sk-test-key-0001", **kw):
        r = await self.post("/providers", json={"kind": kind, "name": kw.get("name", "Fake"), "base_url": url, "api_key": key})
        assert r.status_code == 201, r.text
        return r.json()

    async def add_model(self, provider_id, model="scripted-chat", caps=("chat", "tools", "vision"), **kw):
        r = await self.post("/models", json={"provider_id": provider_id, "model": model, "capabilities": list(caps), "max_retries": 1, "context_window": 128000, **kw})
        assert r.status_code == 201, r.text
        return r.json()

    async def upload(self, name, data, **form):
        r = await self.post("/files", files={"file": (name, data)}, data=form)
        assert r.status_code == 201, r.text
        return r.json()

    async def chat(self, content, conv=None, **kw):
        import json
        conv = conv or (await self.post("/conversations", json={})).json()["id"]
        out = []
        async with self.stream("POST", f"/conversations/{conv}/messages", json={"content": content, **kw}) as r:
            assert r.status_code == 200, await r.aread()
            async for line in r.aiter_lines():
                if line.startswith("data:"):
                    out.append(json.loads(line[5:]))
        return conv, out


def make_client(app) -> Client:
    return Client(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=H, timeout=60)


async def register(app, email):
    c = make_client(app)
    r = await c.post("/auth/register", json={"email": email, "password": PASSWORD})
    assert r.status_code == 201, r.text
    return c


@pytest_asyncio.fixture(loop_scope="session")
async def admin(app):
    c = await register(app, "admin@example.com")
    yield c
    await c.aclose()


@pytest_asyncio.fixture(loop_scope="session")
async def other(app, admin):
    assert (await admin.patch("/admin/system", json={"registration_open": True})).status_code == 204
    c = await register(app, "other@example.com")
    yield c
    await c.aclose()


@pytest_asyncio.fixture(loop_scope="session")
async def ready(admin, provider_url):
    """An administrator with a working model, embedding model and search service."""
    p = await admin.add_provider(f"{provider_url}/v1")
    await admin.add_model(p["id"], price_in=1.0, price_out=2.0)
    await admin.add_model(p["id"], "scripted-embed", ["embeddings"])
    await admin.add_provider(provider_url, "searxng", name="Search")
    return admin


async def work(seconds=90):
    """Run a real worker until the queue is empty."""
    w = Worker(4)
    t = asyncio.create_task(w.run())
    try:
        async with asyncio.timeout(seconds):
            while True:
                await asyncio.sleep(0.2)
                async with session() as db:
                    if not await db.scalar(text("select count(*) from jobs where status in ('queued','running')")):
                        return
    finally:
        w.stopping.set()
        await t


@pytest.fixture(scope="session")
def media(tmp_path_factory) -> Path:
    """Small real files made with real tools."""
    import subprocess

    import docx
    import openpyxl
    from PIL import Image, ImageDraw, ImageFont
    from pptx import Presentation
    d = tmp_path_factory.mktemp("media")
    Image.new("RGB", (400, 300), (200, 20, 20)).save(d / "red.png")
    Image.new("RGB", (400, 300), (20, 20, 200)).save(d / "blue.jpg")
    im = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(im).text((100, 200), "Invoice number 48213\nTotal due 950 euro", fill="black", font=ImageFont.load_default(60))
    im.save(d / "scan.pdf")
    im.save(d / "scan.png")
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    with PdfPages(d / "report.pdf") as pdf:
        for t in ("The Ankara office opened in 2019 with twelve employees.", "Revenue in 2024 reached 4.2 million euro.", "The travel policy limits hotel cost to 140 euro per night."):
            f = Figure(figsize=(8, 4))
            f.text(0.1, 0.5, t)
            pdf.savefig(f)
    doc = docx.Document()
    doc.add_heading("Contract", 1)
    doc.add_paragraph("The notice period is ninety days.")
    t = doc.add_table(2, 2)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(1, 0).text, t.cell(1, 1).text = "Item", "Price", "License", "300"
    doc.save(str(d / "contract.docx"))
    wb = openpyxl.Workbook()
    wb.active.title = "Budget 2025"
    for r in [["dept", "amount"], ["IT", 100], ["HR", 50]]:
        wb.active.append(r)
    wb.save(d / "budget.xlsx")
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text, s.placeholders[1].text = "Roadmap", "Launch in September"
    p.save(str(d / "deck.pptx"))
    (d / "sales.csv").write_text("region,month,sales\nNorth,1,100\nNorth,2,110\nSouth,1,90\nSouth,2,95\nSouth,3,105\nNorth,3,9000\n")
    subprocess.run(["espeak-ng", "-s", "130", "-w", str(d / "speech.wav"), "hello world. the weather is good today."], check=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=red:s=320x240:d=2.5", "-f", "lavfi", "-i", "color=blue:s=320x240:d=2.5",
                    "-i", str(d / "speech.wav"), "-filter_complex", "[0][1]concat=n=2:v=1[v]", "-map", "[v]", "-map", "2:a", "-pix_fmt", "yuv420p", str(d / "clip.mp4")], check=True)
    return d
