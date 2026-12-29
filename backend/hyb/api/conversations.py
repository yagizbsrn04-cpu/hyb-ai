"""Conversations and streaming replies."""
import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update

from ..chat import answer
from ..db import session
from ..errors import AppError, Conflict, NotFound
from ..models import Collection, Conversation, Message, User
from ..rag import file_names
from .deps import DB, CurrentUser, audit, owned

log = structlog.get_logger()
router = APIRouter(tags=["conversations"])
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


def view(c: Conversation) -> dict[str, Any]:
    return {k: getattr(c, k) for k in ("id", "title", "folder", "pinned", "collection_ids", "created_at", "updated_at")}


def view_message(m: Message) -> dict[str, Any]:
    return {k: getattr(m, k) for k in ("id", "seq", "role", "content", "status", "error", "file_ids", "citations", "meta", "created_at")}


@router.get("/conversations")
async def list_conversations(user: CurrentUser, db: DB, q: str = "", limit: Annotated[int, Query(ge=1, le=100)] = 50, offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    where = [Conversation.owner_id == user.id]
    if q:
        inside = select(Message.conversation_id).where(Message.content.icontains(q, autoescape=True))
        where.append(Conversation.title.icontains(q, autoescape=True) | Conversation.id.in_(inside))
    total = await db.scalar(select(func.count()).select_from(Conversation).where(*where))
    rows = (await db.scalars(select(Conversation).where(*where).order_by(Conversation.pinned.desc(), Conversation.updated_at.desc()).limit(limit).offset(offset))).all()
    return {"items": [view(c) for c in rows], "total": total}


class ConversationIn(BaseModel):
    title: str | None = Field(None, max_length=200)
    folder: str | None = Field(None, max_length=80)
    pinned: bool | None = None
    collection_ids: list[uuid.UUID] | None = Field(None, max_length=20)


async def _apply(db: Any, c: Conversation, body: ConversationIn, user: User) -> dict[str, Any]:
    for k in ("title", "folder", "pinned"):
        if (v := getattr(body, k)) is not None:
            setattr(c, k, v.strip() if isinstance(v, str) else v)
    if body.collection_ids is not None:
        for i in body.collection_ids:
            await owned(db, Collection, i, user)
        c.collection_ids = [str(i) for i in body.collection_ids]
    await db.commit()
    await db.refresh(c)
    return view(c)


@router.post("/conversations", status_code=201)
async def create(body: ConversationIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    c = Conversation(id=uuid.uuid4(), owner_id=user.id, title="", folder="", pinned=False, collection_ids=[])
    db.add(c)
    await db.flush()
    return await _apply(db, c, body, user)


@router.get("/conversations/{conversation_id}")
async def get(conversation_id: uuid.UUID, user: CurrentUser, db: DB) -> dict[str, Any]:
    c = await owned(db, Conversation, conversation_id, user)
    rows = (await db.scalars(select(Message).where(Message.conversation_id == c.id).order_by(Message.seq))).all()
    ids = list(dict.fromkeys(str(i) for m in rows for i in m.file_ids))
    files = await file_names(db, user.id, ids)
    return {**view(c), "messages": [view_message(m) for m in rows], "files": [{"id": f.id, "name": f.name, "kind": f.kind, "status": f.status} for f in files]}


@router.patch("/conversations/{conversation_id}")
async def patch(conversation_id: uuid.UUID, body: ConversationIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    return await _apply(db, await owned(db, Conversation, conversation_id, user), body, user)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def remove(conversation_id: uuid.UUID, user: CurrentUser, db: DB, with_files: bool = False) -> None:
    """Deletes the messages. Attached files stay in the knowledge base unless with_files is set."""
    from .files import delete_files
    c = await owned(db, Conversation, conversation_id, user)
    ids = [i for m in (await db.scalars(select(Message).where(Message.conversation_id == c.id))).all() for i in m.file_ids]
    files = await file_names(db, user.id, list(dict.fromkeys(ids))) if with_files else []
    await db.delete(c)
    audit(db, user.id, "conversation.deleted", conversation_id, files=len(files))
    await delete_files(db, user, files)


@router.get("/conversations/{conversation_id}/export")
async def export(conversation_id: uuid.UUID, user: CurrentUser, db: DB) -> PlainTextResponse:
    c = await owned(db, Conversation, conversation_id, user)
    rows = (await db.scalars(select(Message).where(Message.conversation_id == c.id).order_by(Message.seq))).all()
    out = [f"# {c.title}"]
    for m in rows:
        out.append(f"## {'You' if m.role == 'user' else 'HYB AI'}\n\n{m.content}")
        if m.citations:
            out.append("\n".join(f"[{s['n']}] {s.get('title')} {s.get('url') or ('p. ' + str(s['page']) if s.get('page') else '')}".rstrip() for s in m.citations))
    return PlainTextResponse("\n\n".join(out) + "\n", media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="conversation-{str(c.id)[:8]}.md"'})


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)
    file_ids: list[uuid.UUID] = Field([], max_length=20)
    model_id: uuid.UUID | None = None


class RegenerateIn(BaseModel):
    model_id: uuid.UUID | None = None


@router.post("/conversations/{conversation_id}/messages")
async def send(conversation_id: uuid.UUID, body: MessageIn, user: CurrentUser, db: DB) -> StreamingResponse:
    c = await _locked(db, conversation_id, user)
    ids = [str(i) for i in body.file_ids]
    if len(await file_names(db, user.id, ids)) != len(set(ids)):
        raise NotFound("An attached file does not exist.")
    seq = (await db.scalar(select(func.max(Message.seq)).where(Message.conversation_id == c.id)) or 0) + 1
    db.add(Message(id=uuid.uuid4(), conversation_id=c.id, seq=seq, role="user", content=body.content, file_ids=ids))
    if not c.title:
        c.title = " ".join(body.content.split())[:80]
    return await _reply(db, c, user, seq + 1, body.model_id)


@router.post("/conversations/{conversation_id}/regenerate")
async def regenerate(conversation_id: uuid.UUID, body: RegenerateIn, user: CurrentUser, db: DB) -> StreamingResponse:
    c = await _locked(db, conversation_id, user)
    last = await db.scalar(select(Message).where(Message.conversation_id == c.id, Message.role == "user").order_by(Message.seq.desc()).limit(1))
    if last is None:
        raise Conflict("There is no message to answer.")
    await db.execute(delete(Message).where(Message.conversation_id == c.id, Message.seq > last.seq))
    return await _reply(db, c, user, last.seq + 1, body.model_id)


async def _locked(db: Any, conversation_id: uuid.UUID, user: User) -> Conversation:
    """Serialises writers, and refuses a second reply while one is being written."""
    c = await owned(db, Conversation, conversation_id, user)
    await db.refresh(c, with_for_update=True)
    busy = await db.scalar(select(Message.id).where(Message.conversation_id == c.id, Message.status == "streaming", Message.created_at > func.now() - func.make_interval(0, 0, 0, 0, 0, 30)))
    if busy:
        raise Conflict("HYB AI is still answering in this conversation. Stop that answer first.", code="busy")
    return c


async def _reply(db: Any, c: Conversation, user: User, seq: int, model_id: uuid.UUID | None) -> StreamingResponse:
    reply = Message(id=uuid.uuid4(), conversation_id=c.id, seq=seq, role="assistant", content="", status="streaming")
    db.add(reply)
    c.updated_at = func.now()
    await db.commit()
    history = list((await db.scalars(select(Message).where(Message.conversation_id == c.id, Message.seq < seq).order_by(Message.seq))).all())
    history = [m for m in history if m.content]
    await db.refresh(c)
    # An answer can take minutes. Its database connection goes back to the pool now.
    await db.close()
    return StreamingResponse(_stream(user, c, reply.id, history, model_id), media_type="text/event-stream", headers=SSE_HEADERS)


async def _finish(reply_id: uuid.UUID, **values: Any) -> dict[str, Any] | None:
    async with session() as db:
        await db.execute(update(Message).where(Message.id == reply_id).values(**values))
        await db.commit()
        m = await db.get(Message, reply_id)
        return view_message(m) if m else None


async def _stream(user: User, c: Conversation, reply_id: uuid.UUID, history: list[Message], model_id: uuid.UUID | None) -> AsyncIterator[str]:
    """Generation runs as its own task, so that a closed connection still leaves a correctly stored message."""
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    text = ""

    async def generate() -> None:
        nonlocal text
        try:
            async for ev in answer(user, c, history, model_id):
                if ev["type"] == "delta":
                    text += ev["text"]
                elif ev["type"] == "final":
                    saved = await _finish(reply_id, content=ev["content"], citations=ev["citations"], meta=ev["meta"], status="complete")
                    ev = {"type": "done", "message": saved}
                await queue.put(ev)
        except asyncio.CancelledError:
            await asyncio.shield(_finish(reply_id, content=text, status="stopped"))
            raise
        except AppError as e:
            await queue.put({"type": "error", "code": e.code, "message": e.message, "saved": await _finish(reply_id, content=text, status="failed", error=e.message)})
        except Exception as e:
            log.exception("chat_failed", kind=type(e).__name__)
            message = "The answer failed because of an internal error."
            await queue.put({"type": "error", "code": "internal", "message": message, "saved": await _finish(reply_id, content=text, status="failed", error=message)})
        finally:
            await queue.put(None)
    work = asyncio.create_task(generate())
    try:
        yield sse({"type": "start", "reply_id": reply_id, "title": c.title})
        while True:
            try:
                ev = await asyncio.wait_for(queue.get(), 15)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            if ev is None:
                break
            yield sse(ev)
    finally:
        work.cancel()
        await asyncio.gather(work, return_exceptions=True)
