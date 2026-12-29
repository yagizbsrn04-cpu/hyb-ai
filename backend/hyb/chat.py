"""Ordinary conversations: context assembly, retrieval, streaming and citation checks."""
import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import func, or_, select, update

from . import storage
from .db import session
from .errors import AppError, NoModel
from .models import Conversation, File, Memory, Message, User
from .processing.pipeline import as_image
from .providers import router
from .providers.base import Completion, Msg
from .rag import file_names, search, terms_query
from .sources import SourceBook, verify
from .trust import RULES, external

log = structlog.get_logger()
MAX_IMAGES = 6


async def relevant_memories(owner_id: uuid.UUID, text: str, limit: int = 8) -> list[Memory]:
    """Entries that share words with the message come first, then the most recent ones."""
    now = datetime.now(UTC)
    async with session() as db:
        q = select(Memory).where(Memory.owner_id == owner_id, or_(Memory.expires_at.is_(None), Memory.expires_at > now))
        tq = terms_query(text)
        rank = func.ts_rank(Memory.tsv, func.to_tsquery("simple", tq)).desc() if tq else Memory.created_at.desc()
        rows = list((await db.scalars(q.order_by(rank, Memory.created_at.desc()).limit(limit))).all())
        if rows:
            await db.execute(update(Memory).where(Memory.id.in_([m.id for m in rows])).values(last_used_at=now, updated_at=Memory.updated_at))
            await db.commit()
    return rows


async def _context_window(owner_id: uuid.UUID, need: set[str], model_id: uuid.UUID | None) -> int:
    options = await router.candidates(owner_id, need, model_id)
    return options[0][0].context_window


async def answer(user: User, conv: Conversation, history: list[Message], model_id: uuid.UUID | None) -> AsyncIterator[dict[str, Any]]:
    """Yields events for the client. The caller stores the outcome."""
    question = history[-1]
    book = SourceBook()
    system = [f"You are HYB AI, a helpful assistant. Today is {datetime.now(UTC):%Y-%m-%d}. Answer in the language of the user's message, in Markdown.", RULES]
    if (user.preferences.get("memory") or {}).get("use", True) and (memories := await relevant_memories(user.id, question.content)):
        system.append("Things the user asked you to remember. Use them only when relevant:\n" + "\n".join(f"- {m.content}" for m in memories))
        yield {"type": "memory", "count": len(memories)}

    attached = list(dict.fromkeys(str(i) for m in history for i in m.file_ids))
    async with session() as db:
        files = await file_names(db, user.id, attached)
    waiting = [f for f in files if f.status in ("queued", "processing")]
    if waiting:
        yield {"type": "status", "code": "waiting_for_files"}
        files = await _wait(user.id, attached)
    broken = [f for f in files if f.status == "failed"]
    if broken:
        system.append("These attached files could not be processed. Tell the user: " + "; ".join(f"{f.name}: {f.error}" for f in broken))

    current = {str(i) for i in question.file_ids}
    # Images of the current message come first; earlier ones fill the remaining places.
    images = sorted((f for f in files if f.kind == "image" and f.status == "ready"), key=lambda f: str(f.id) not in current)[:MAX_IMAGES]
    ready = [f.id for f in files if f.status == "ready"]
    collections = [uuid.UUID(c) for c in conv.collection_ids]
    if ready or collections:
        yield {"type": "status", "code": "searching_files"}
        passages = await search(user.id, question.content, file_ids=ready, collection_ids=collections, limit=10)
        if not passages and ready:
            passages = await _openings(user.id, ready)
        blocks = []
        for p in passages:
            n = book.add(p.citation(0))
            blocks.append(f"[{n}] {p.file_name}, {p.where()}\n" + external(p.file_name, p.text))
        if blocks:
            system.append("Passages from the user's files. Base statements about the files on them and cite them with their number, like [1]. If the answer is not in "
                          "them, say so; the passages are a selection, not the whole files.\n\n" + "\n\n".join(blocks))
        else:
            system.append("A search of the user's files found nothing relevant. Say so if the question is about the files.")

    need = {"chat"}
    pictures = []
    if images:
        try:
            await router.candidates(user.id, {"chat", "vision"}, model_id)
            need.add("vision")
            pictures = [as_image(storage.preview(user.id, f.id)) for f in images if storage.preview(user.id, f.id).exists()]
        except NoModel as e:
            if e.code == "model_incapable":
                raise
            system.append("The user attached images, but no vision model is configured. Only text found by OCR is available. Say this clearly.")
    window = await _context_window(user.id, need, model_id)
    prompt = "\n\n".join(system)
    room = int(window * 0.7) - router.estimate_tokens(prompt) - 1500 * len(pictures)
    messages: list[Msg] = []
    for m in reversed(history):
        room -= router.estimate_tokens(m.content)
        if room < 0 and messages:
            yield {"type": "status", "code": "history_trimmed"}
            break
        messages.insert(0, Msg("user" if m.role == "user" else "assistant", m.content))
    while messages and messages[0].role != "user":
        messages.pop(0)
    messages[-1].images = pictures

    ctx = router.CallContext(user.id, "chat", model_id=model_id)
    async for piece in router.stream_chat(ctx, messages, system=prompt):
        if isinstance(piece, Completion):
            text, used, bad = verify(piece.text, book)
            yield {"type": "final", "content": text, "citations": used, "meta": {"model": ctx.used[-1], "input_tokens": piece.input_tokens, "output_tokens": piece.output_tokens,
                                                                              "removed_citations": bad, "truncated": piece.stop in ("length", "max_tokens", "MAX_TOKENS")}}
        else:
            yield {"type": "delta", "text": piece}


async def _wait(owner_id: uuid.UUID, ids: list[str], seconds: int = 600) -> list[File]:
    for _ in range(seconds):
        async with session() as db:
            files = await file_names(db, owner_id, ids)
        if all(f.status in ("ready", "failed") for f in files):
            return files
        await asyncio.sleep(1)
    raise AppError("The attached files are still being processed. Try again when they are ready.", code="files_not_ready")


async def _openings(owner_id: uuid.UUID, ids: list[uuid.UUID]) -> list[Any]:
    """For questions like 'summarise this' that share no words with the file: how each file begins."""
    from .models import Chunk
    from .rag import Passage
    async with session() as db:
        rows = (await db.execute(select(Chunk, File.name).join(File, File.id == Chunk.file_id).where(Chunk.owner_id == owner_id, Chunk.file_id.in_(ids), Chunk.position < 8)
                                 .order_by(Chunk.position).limit(12)))
    return [Passage(c.id, str(c.file_id), name, c.text, c.page, c.label, c.start_ms) for c, name in rows]
