"""Uploads, collections, document search and file content."""
import asyncio
import re
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Form, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .. import storage
from ..config import get_settings
from ..errors import AppError, Conflict, NotFound
from ..jobs import enqueue
from ..models import Chunk, Collection, File, Segment, User
from ..processing.sniff import sniff
from ..rag import search
from ..tools.builtin import speech
from .deps import DB, CurrentUser, audit, owned

router = APIRouter(tags=["knowledge"])
# Only types a browser renders without running anything are shown inline.
INLINE = {"image/png", "image/jpeg", "image/webp", "image/gif", "audio/mpeg", "audio/wav", "audio/mp4", "audio/ogg", "audio/flac", "video/mp4", "video/webm", "video/quicktime"}


def view_file(f: File) -> dict[str, Any]:
    return {k: getattr(f, k) for k in ("id", "name", "kind", "format", "mime", "size", "status", "progress", "error", "meta", "collection_id", "task_id", "created_at")} | {
        "vector_index": f.embedding_model is not None}


def clean_name(name: str) -> str:
    name = re.sub(r"[\x00-\x1f\x7f/\\]", "_", name).strip(" .")
    return name[-200:] or "file"


@router.post("/files", status_code=201)
async def upload(user: CurrentUser, db: DB, file: UploadFile, collection_id: Annotated[uuid.UUID | None, Form()] = None) -> dict[str, Any]:
    s = get_settings()
    if collection_id:
        await owned(db, Collection, collection_id, user)
    used = await db.scalar(select(func.coalesce(func.sum(File.size), 0)).where(File.owner_id == user.id)) or 0
    room = s.user_storage_mb * 1024 * 1024 - int(used)
    if room <= 0:
        raise AppError("Your storage is full. Delete files to make room.", code="storage_full", status=413)
    name, file_id = clean_name(file.filename or "file"), uuid.uuid4()
    path = storage.original(user.id, file_id)

    async def chunks() -> Any:
        while data := await file.read(1024 * 1024):
            yield data
    try:
        size, digest = await storage.save_stream(chunks(), path, min(s.max_upload_mb * 1024 * 1024, room))
        kind = await asyncio.to_thread(sniff, path, name)
        if kind.kind in ("document", "data", "image") and size > s.max_document_mb * 1024 * 1024:
            raise AppError(f"Documents and images can be up to {s.max_document_mb} MB.", code="file_too_large", status=413)
        row = File(id=file_id, owner_id=user.id, collection_id=collection_id, name=name, kind=kind.kind, format=kind.format, mime=kind.mime, size=size, sha256=digest)
        db.add(row)
        await enqueue(db, "process_file", file_id, user.id)
        await db.commit()
    except BaseException:
        await storage.delete_file(user.id, file_id)
        raise
    await db.refresh(row)
    return view_file(row)


@router.get("/files")
async def list_files(user: CurrentUser, db: DB, collection_id: uuid.UUID | None = None, q: str = "", kind: str = "", include_task_files: bool = False,
                     limit: Annotated[int, Query(ge=1, le=100)] = 50, offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    where = [File.owner_id == user.id]
    if collection_id:
        where.append(File.collection_id == collection_id)
    if q:
        where.append(File.name.icontains(q, autoescape=True))
    if kind:
        where.append(File.kind == kind)
    if not include_task_files:
        where.append(File.task_id.is_(None))
    total = await db.scalar(select(func.count()).select_from(File).where(*where))
    rows = (await db.scalars(select(File).where(*where).order_by(File.created_at.desc(), File.id).limit(limit).offset(offset))).all()
    return {"items": [view_file(f) for f in rows], "total": total}


@router.get("/files/{file_id}")
async def get_file(file_id: uuid.UUID, user: CurrentUser, db: DB) -> dict[str, Any]:
    f = await owned(db, File, file_id, user)
    n = await db.scalar(select(func.count()).select_from(Chunk).where(Chunk.file_id == f.id))
    return {**view_file(f), "chunks": n}


@router.get("/files/{file_id}/segments")
async def segments(file_id: uuid.UUID, user: CurrentUser, db: DB, limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0) -> list[dict[str, Any]]:
    f = await owned(db, File, file_id, user)
    rows = (await db.scalars(select(Segment).where(Segment.file_id == f.id).order_by(Segment.position).limit(limit).offset(offset))).all()
    return [{"position": s.position, "kind": s.kind, "text": s.text[:20_000], "page": s.page, "label": s.label, "start_ms": s.start_ms, "end_ms": s.end_ms, "speaker": s.speaker} for s in rows]


@router.get("/files/{file_id}/content")
async def content(file_id: uuid.UUID, user: CurrentUser, db: DB, preview: bool = False) -> Response:
    f = await owned(db, File, file_id, user)
    path = storage.preview(user.id, f.id) if preview else storage.original(user.id, f.id)
    if not path.exists():
        raise NotFound("This file has no stored content.")
    mime = "image/jpeg" if preview and f.task_id is None else f.mime  # charts made by tasks are shown as they are
    inline = mime in INLINE
    return FileResponse(path, media_type=mime if inline else "application/octet-stream", filename=f.name, content_disposition_type="inline" if inline else "attachment",
                        headers={"Content-Security-Policy": "sandbox; default-src 'none'", "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300"})


class FilePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    collection_id: uuid.UUID | None = None


@router.patch("/files/{file_id}")
async def patch_file(file_id: uuid.UUID, body: FilePatch, user: CurrentUser, db: DB) -> dict[str, Any]:
    f = await owned(db, File, file_id, user)
    if body.name:
        f.name = clean_name(body.name)
    if "collection_id" in body.model_fields_set:
        if body.collection_id:
            await owned(db, Collection, body.collection_id, user)
        f.collection_id = body.collection_id
    await db.commit()
    await db.refresh(f)
    return view_file(f)


@router.post("/files/{file_id}/reindex", status_code=202)
async def reindex(file_id: uuid.UUID, user: CurrentUser, db: DB) -> dict[str, Any]:
    f = await owned(db, File, file_id, user)
    if f.task_id:
        raise AppError("Files made by a task are not indexed.")
    f.status, f.error, f.progress = "queued", None, ""
    await enqueue(db, "process_file", f.id, user.id)
    await db.commit()
    await db.refresh(f)
    return view_file(f)


async def delete_files(db: Any, user: User, rows: list[File]) -> None:
    ids = [f.id for f in rows]
    for f in rows:
        await db.delete(f)
    await db.commit()
    for i in ids:
        await storage.delete_file(user.id, i)


@router.delete("/files/{file_id}", status_code=204)
async def delete_file(file_id: uuid.UUID, user: CurrentUser, db: DB) -> None:
    f = await owned(db, File, file_id, user)
    audit(db, user.id, "file.deleted", file_id)
    await delete_files(db, user, [f])


class CollectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=2000)
    agent_access: bool = True


@router.get("/collections")
async def list_collections(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    rows = (await db.execute(select(Collection, func.count(File.id)).outerjoin(File, File.collection_id == Collection.id).where(Collection.owner_id == user.id)
                             .group_by(Collection.id).order_by(Collection.name)))
    return [{"id": c.id, "name": c.name, "description": c.description, "agent_access": c.agent_access, "files": n} for c, n in rows]


async def _save_collection(db: Any, c: Collection, body: CollectionIn, user: User) -> dict[str, Any]:
    if await db.scalar(select(Collection.id).where(Collection.owner_id == user.id, Collection.name == body.name.strip(), Collection.id != c.id)):
        raise Conflict("You already have a collection with this name.")
    c.name, c.description, c.agent_access = body.name.strip(), body.description, body.agent_access
    db.add(c)
    await db.commit()
    return {"id": c.id, "name": c.name, "description": c.description, "agent_access": c.agent_access}


@router.post("/collections", status_code=201)
async def add_collection(body: CollectionIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    return await _save_collection(db, Collection(id=uuid.uuid4(), owner_id=user.id, name=""), body, user)


@router.put("/collections/{collection_id}")
async def put_collection(collection_id: uuid.UUID, body: CollectionIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    with db.no_autoflush:
        return await _save_collection(db, await owned(db, Collection, collection_id, user), body, user)


@router.delete("/collections/{collection_id}", status_code=204)
async def delete_collection(collection_id: uuid.UUID, user: CurrentUser, db: DB, with_files: bool = False) -> None:
    c = await owned(db, Collection, collection_id, user)
    files = list((await db.scalars(select(File).where(File.collection_id == c.id, File.owner_id == user.id))).all()) if with_files else []
    await db.delete(c)
    audit(db, user.id, "collection.deleted", collection_id, files=len(files))
    await delete_files(db, user, files)


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    collection_id: uuid.UUID | None = None
    limit: int = Field(10, ge=1, le=50)


@router.post("/search")
async def search_files(body: SearchIn, user: CurrentUser) -> list[dict[str, Any]]:
    found = await search(user.id, body.query, collection_ids=[body.collection_id] if body.collection_id else None, limit=body.limit, for_agent=False)
    return [{**p.citation(i), "score": p.score} for i, p in enumerate(found, 1)]




class SpeechIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    language: Literal["en", "tr"] = "en"


@router.post("/speech")
async def speak(body: SpeechIn, user: CurrentUser) -> Response:
    """Reads text aloud with the user's speech model, or with the basic built-in voice."""
    audio, fmt = await speech(user.id, body.text, body.language)
    return Response(audio, media_type="audio/mpeg" if fmt == "mp3" else "audio/wav", headers={"Cache-Control": "no-store"})
