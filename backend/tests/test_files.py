import io
import zipfile

import pytest

from hyb.errors import AppError
from hyb.processing.media import sample_times
from hyb.processing.sniff import sniff
from hyb.rag import make_chunks, split_text

from .conftest import work


async def ingest(c, media, *names):
    ids = {n: (await c.upload(n, (media / n).read_bytes()))["id"] for n in names}
    await work()
    out = {}
    for n, i in ids.items():
        f = (await c.get(f"/files/{i}")).json()
        assert f["status"] == "ready", (n, f["error"])
        out[n] = f | {"segments": (await c.get(f"/files/{i}/segments", params={"limit": 200})).json()}
    return out


def test_split_keeps_all_words():
    words = [f"w{i}" for i in range(2000)]
    parts = split_text(" ".join(words))
    assert all(len(p) <= 1400 for p in parts) and set(" ".join(parts).split()) == set(words)
    assert split_text("x" * 5000)  # no spaces at all


def test_chunks_do_not_cross_pages():
    c = make_chunks([{"text": "one", "kind": "text", "page": 1}, {"text": "two", "kind": "text", "page": 2}])
    assert [(x["text"], x["page"]) for x in c] == [("one", 1), ("two", 2)]


def test_sampling():
    t = sample_times(100, [12.0, 55.0], 10, 100)
    assert 0.0 in t and 12.4 in t and 55.4 in t and t == sorted(t)
    assert len(sample_times(7200, [], 1, 48)) == 48


async def test_documents(admin, media):
    r = await ingest(admin, media, "report.pdf", "contract.docx", "budget.xlsx", "deck.pptx", "sales.csv", "scan.pdf")
    assert r["report.pdf"]["meta"]["pages"] == 3 and r["report.pdf"]["segments"][1]["page"] == 2 and "4.2 million" in r["report.pdf"]["segments"][1]["text"]
    assert any(s["kind"] == "table" and "License | 300" in s["text"] for s in r["contract.docx"]["segments"])
    assert r["contract.docx"]["segments"][0]["label"] == "Contract"
    assert r["budget.xlsx"]["meta"]["tables"][0]["name"] == "budget_2025"
    assert r["deck.pptx"]["segments"][0]["label"] == "Roadmap" and r["sales.csv"]["meta"]["tables"][0]["rows"] == 6
    scan = [s for s in r["scan.pdf"]["segments"] if s["kind"] == "ocr"]
    assert scan and "48213" in scan[0]["text"] and scan[0]["page"] == 1


async def test_image_reaches_vision_model(ready, media):
    r = await ingest(ready, media, "red.png", "scan.png")
    assert "red" in r["red.png"]["segments"][0]["text"]
    assert any("48213" in s["text"] for s in r["scan.png"]["segments"] if s["kind"] == "ocr")
    p = await ready.get(f"/files/{r['red.png']['id']}/content", params={"preview": True})
    assert p.headers["content-type"] == "image/jpeg" and "sandbox" in p.headers["content-security-policy"]


async def test_audio_with_builtin_recognition(admin, media):
    r = (await ingest(admin, media, "speech.wav"))["speech.wav"]
    text = " ".join(s["text"] for s in r["segments"]).lower()
    assert r["meta"]["speech"]["engine"] == "builtin-basic-english"
    assert "weather" in text or "hello" in text or "good" in text, text
    assert r["segments"][0]["start_ms"] is not None


async def test_video_uses_real_frames_and_audio(ready, media, provider_url):
    p = await ready.add_provider(f"{provider_url}/v1", name="Speech")
    await ready.add_model(p["id"], "whisper-scripted", ["stt"])
    r = (await ingest(ready, media, "clip.mp4"))["clip.mp4"]
    assert r["meta"]["visual"]["scenes"] == 2 and r["meta"]["visual"]["described_frames"] == r["meta"]["visual"]["frames"]
    frames = [s for s in r["segments"] if s["kind"] == "frame"]
    assert "red" in frames[0]["text"] and "blue" in frames[-1]["text"] and frames[-1]["start_ms"] >= 2500
    assert any(s["kind"] == "transcript" and "budget" in s["text"] for s in r["segments"])
    assert [s["start_ms"] for s in r["segments"]] == sorted(s["start_ms"] for s in r["segments"])


async def test_search_is_hybrid_and_cites_pages(ready, media):
    r = await ingest(ready, media, "report.pdf", "contract.docx")
    assert r["report.pdf"]["vector_index"]
    hits = (await ready.post("/search", json={"query": "hotel cost limit"})).json()
    assert hits[0]["title"] == "report.pdf" and hits[0]["page"] == 3


async def test_reindex_and_delete(ready, media):
    from sqlalchemy import text

    from hyb.db import session
    from hyb.storage import file_dir
    f = (await ingest(ready, media, "report.pdf"))["report.pdf"]
    n = f["chunks"]
    await ready.post(f"/files/{f['id']}/reindex")
    await work()
    assert (await ready.get(f"/files/{f['id']}")).json()["chunks"] == n
    uid = (await ready.get("/me")).json()["id"]
    assert (await ready.delete(f"/files/{f['id']}")).status_code == 204
    async with session() as db:
        assert await db.scalar(text("select (select count(*) from chunks) + (select count(*) from segments)")) == 0
    assert not file_dir(uid, f["id"]).exists()


def _zip(entries, **kw):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in entries.items():
            z.writestr(n, d)
    return b.getvalue()


@pytest.mark.parametrize(("name", "data"), [
    ("a.pdf", b"MZ\x90\x00 not a pdf"), ("a.exe", b"MZ\x90\x00"), ("a.png", b"%PDF-1.7 ..."), ("a.html", b"\x00\x01"), ("a.json", b"{bad"), ("empty.txt", b""),
    ("slip.zip", _zip({"../../etc/cron.d/x": "bad"})), ("abs.zip", _zip({"/etc/x": "bad"})), ("bomb.zip", _zip({"a.txt": b"0" * 60_000_000})),
    ("macro.docx", _zip({"word/document.xml": "<x/>", "word/vbaProject.bin": "x"})),
])
async def test_bad_uploads_are_refused_and_removed(admin, name, data):
    r = await admin.post("/files", files={"file": (name, data)})
    assert r.status_code == 415, r.text
    assert (await admin.get("/files")).json()["total"] == 0
    from hyb.config import get_settings
    mine = get_settings().files_dir / (await admin.get("/me")).json()["id"]
    assert not any(p.is_file() for p in mine.rglob("*"))


async def test_size_limit(admin):
    from hyb.config import get_settings
    get_settings().max_upload_mb = 1
    try:
        assert (await admin.post("/files", files={"file": ("big.txt", b"a" * 1_500_000)})).status_code == 413
    finally:
        get_settings().max_upload_mb = 200


async def test_names_cannot_escape(admin):
    f = await admin.upload("../../../evil.txt", b"hello")
    assert "/" not in f["name"]
    r = await admin.get(f"/files/{f['id']}/content")
    assert r.headers["content-disposition"].startswith("attachment")


async def test_damaged_file_is_reported(admin):
    f = await admin.upload("broken.pdf", b"%PDF-1.7\ngarbage")
    await work()
    f = (await admin.get(f"/files/{f['id']}")).json()
    assert f["status"] == "failed" and "damaged" in f["error"]


def test_sniff_rejects_encrypted_zip(tmp_path):
    data = bytearray(_zip({"a.txt": "x"}))
    i = data.rfind(b"PK\x01\x02")
    data[i + 8] |= 1
    (tmp_path / "x").write_bytes(data)
    with pytest.raises(AppError):
        sniff(tmp_path / "x", "a.zip")


async def test_speech_output(admin, provider_url):
    r = await admin.post("/speech", json={"text": "Good morning"})
    assert r.headers["content-type"] == "audio/wav" and r.content.startswith(b"RIFF") and len(r.content) > 10_000
    p = await admin.add_provider(f"{provider_url}/v1")
    await admin.add_model(p["id"], "scripted-voice", ["tts"])
    r = await admin.post("/speech", json={"text": "Good morning"})
    assert r.headers["content-type"] == "audio/mpeg" and r.content.startswith(b"ID3")
