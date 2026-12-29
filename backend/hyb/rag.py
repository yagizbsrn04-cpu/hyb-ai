"""Chunking, indexing and hybrid retrieval.

Keyword search always works. Vector search is added when the user has an embedding model, and the two rankings are
merged with reciprocal rank fusion. A chunk is compared only with query vectors from the model that embedded it.
"""
import re
import uuid
from dataclasses import asdict, dataclass
from typing import Any

import structlog
from sqlalchemy import ColumnElement, String, cast, delete, func, or_, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from .db import session
from .errors import NoModel, ProviderError
from .models import Chunk, Collection, File, ModelConfig, Segment
from .providers import router

log = structlog.get_logger()
CHUNK_CHARS = 1400
OVERLAP = 200
RRF_K = 60


@dataclass
class Passage:
    chunk_id: int
    file_id: str
    file_name: str
    text: str
    page: int | None
    label: str
    start_ms: int | None
    score: float = 0.0

    def where(self) -> str:
        if self.page:
            return f"page {self.page}"
        if self.start_ms is not None:
            s = self.start_ms // 1000
            return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}"
        return self.label

    def citation(self, n: int) -> dict[str, Any]:
        d = asdict(self)
        return {"n": n, "type": "file", "file_id": d["file_id"], "title": d["file_name"], "page": d["page"],
                "label": d["label"], "start_ms": d["start_ms"], "quote": d["text"][:600]}


def split_text(text: str, size: int = CHUNK_CHARS, overlap: int = OVERLAP) -> list[str]:
    """Split at the largest natural boundary that fits: paragraph, line, sentence, then word."""
    text = text.strip()
    out: list[str] = []
    while len(text) > size:
        window = text[:size]
        cut = 0
        for sep in ("\n\n", "\n", ". ", " "):
            pos = window.rfind(sep)
            if pos > size // 2:
                cut = pos + len(sep)
                break
        cut = cut or size
        out.append(text[:cut].strip())
        back = max(cut - overlap, 1)
        space = text.find(" ", back, cut)
        text = text[space + 1 if space != -1 else cut:].strip()
    if text:
        out.append(text)
    return out


def make_chunks(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Chunks never cross a page, so page citations stay exact. Short timed segments are merged first."""
    merged: list[dict[str, Any]] = []
    for s in segments:
        text = s["text"]
        if s.get("speaker"):
            text = f"{s['speaker']}: {text}"
        prev = merged[-1] if merged else None
        if (prev and s["kind"] == "transcript" == prev["kind"] and len(prev["text"]) + len(text) < 700):
            prev["text"] += " " + text
            continue
        merged.append({"text": text, "kind": s["kind"], "page": s.get("page"), "label": s.get("label") or "",
                       "start_ms": s.get("start_ms")})
    return [{"text": part, "page": m["page"], "label": m["label"], "start_ms": m["start_ms"]}
            for m in merged for part in split_text(m["text"])]


def model_key(m: ModelConfig) -> str:
    return f"{m.provider_id}:{m.model}"


async def index_file(db: AsyncSession, file: File, segments: list[dict[str, Any]], progress: Any = None) -> dict[str, Any]:
    chunks = make_chunks(segments)
    vectors: list[list[float]] = []
    key = None
    note = "keyword"
    ctx = router.CallContext(file.owner_id, "embedding")
    try:
        chosen: uuid.UUID | None = None
        for i in range(0, len(chunks), 64):
            if progress:
                await progress(f"indexing {int(100 * i / len(chunks))}%")
            # The first batch picks the model; the rest must use the same one.
            got, m = await router.embed(ctx, [c["text"] for c in chunks[i:i + 64]], model_id=chosen)
            chosen, key = m.id, model_key(m)
            vectors += got
        note = "hybrid" if vectors else "keyword"
    except NoModel:
        pass
    except ProviderError as e:
        vectors, key = [], None
        note = "keyword (embedding failed: " + e.message[:120] + ")"
    await db.execute(delete(Chunk).where(Chunk.file_id == file.id))
    await db.execute(delete(Segment).where(Segment.file_id == file.id))
    db.add_all(Segment(file_id=file.id, position=i, kind=s["kind"], text=s["text"], page=s.get("page"), label=s.get("label") or "",
                       start_ms=s.get("start_ms"), end_ms=s.get("end_ms"), speaker=s.get("speaker")) for i, s in enumerate(segments))
    db.add_all(Chunk(owner_id=file.owner_id, file_id=file.id, position=i, **c, embedding=vectors[i] if vectors else None,
                     embedding_model=key if vectors else None) for i, c in enumerate(chunks))
    file.embedding_model = key
    return {"chunks": len(chunks), "index": note}


def terms_query(text: str) -> str | None:
    """Any-word query. Prefix matching lets suffixed words match, which matters for Turkish."""
    words = [w for w in re.findall(r"\w+", text.lower()) if len(w) > 1][:40]
    return " | ".join(f"{w}:*" if len(w) > 3 else w for w in dict.fromkeys(words)) or None


async def search(owner_id: uuid.UUID, query: str, *, file_ids: list[uuid.UUID] | None = None,
                 collection_ids: list[uuid.UUID] | None = None, limit: int = 8, for_agent: bool = True,
                 mode: str = "hybrid", ctx: router.CallContext | None = None) -> list[Passage]:
    scope: list[ColumnElement[bool]] = [Chunk.owner_id == owner_id, File.owner_id == owner_id, File.status == "ready"]
    picked: list[ColumnElement[bool]] = []
    if file_ids is not None:
        picked.append(File.id.in_(file_ids))
    if collection_ids is not None:
        picked.append(File.collection_id.in_(collection_ids))
    if picked:
        scope.append(or_(*picked))
    if for_agent:
        # Naming a file is permission for that file. Otherwise closed collections stay closed.
        allowed = or_(File.collection_id.is_(None), Collection.agent_access.is_(True))
        scope.append(or_(File.id.in_(file_ids), allowed) if file_ids else allowed)
    base = select(Chunk, File.name).join(File, File.id == Chunk.file_id).outerjoin(Collection, Collection.id == File.collection_id).where(*scope)
    scores: dict[int, float] = {}
    found: dict[int, tuple[Chunk, str]] = {}
    async with session() as db:
        if mode != "vector" and (tq := terms_query(query)):
            q = cast(func.to_tsquery("simple", tq), TSQUERY)
            rows = (await db.execute(base.where(Chunk.tsv.op("@@")(q)).order_by(func.ts_rank_cd(Chunk.tsv, q, 1).desc(), Chunk.id).limit(limit * 4)))
            for rank, (c, name) in enumerate(rows):
                scores[c.id] = scores.get(c.id, 0) + 1 / (RRF_K + rank + 1)
                found[c.id] = (c, name)
        if mode != "keyword" and await db.scalar(select(func.count()).select_from(base.where(Chunk.embedding.is_not(None)).limit(1).subquery())):
            try:
                vecs, m = await router.embed(ctx or router.CallContext(owner_id, "embedding"), [query], query=True)
                rows = (await db.execute(base.where(Chunk.embedding_model == model_key(m))
                                         .order_by(Chunk.embedding.cosine_distance(vecs[0]), Chunk.id).limit(limit * 4)))
                for rank, (c, name) in enumerate(rows):
                    scores[c.id] = scores.get(c.id, 0) + 1 / (RRF_K + rank + 1)
                    found[c.id] = (c, name)
            except (NoModel, ProviderError) as e:
                if mode == "vector":
                    raise
                log.warning("vector_search_skipped", code=e.code)
    top = sorted(scores, key=lambda i: -scores[i])[:limit]
    return [Passage(c.id, str(c.file_id), name, c.text, c.page, c.label, c.start_ms, round(scores[i], 5))
            for i in top for c, name in [found[i]]]


async def file_names(db: AsyncSession, owner_id: uuid.UUID, ids: list[str]) -> list[File]:
    """Load the user's own files, in the order asked for. Foreign or unknown ids are simply absent."""
    if not ids:
        return []
    rows = (await db.scalars(select(File).where(File.owner_id == owner_id, cast(File.id, String).in_([str(i) for i in ids])))).all()
    by_id = {str(f.id): f for f in rows}
    return [by_id[str(i)] for i in ids if str(i) in by_id]
