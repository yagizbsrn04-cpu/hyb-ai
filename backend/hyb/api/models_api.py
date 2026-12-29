"""Model Hub: providers, credentials, models, connection tests and usage."""
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy import func, select

from .. import jobs
from ..errors import AppError, Conflict
from ..models import ModelConfig, Provider, Task, UsageRecord, User
from ..providers import router as models
from ..providers.base import CAPABILITIES, ChatRequest, Completion, Msg
from ..security import check_url, encrypt
from ..tools.web import SEARCH_KINDS, search_with
from .deps import DB, CurrentUser, audit, owned

router = APIRouter(tags=["models"])
Kind = Literal["openai", "anthropic", "gemini", "huggingface", "ollama", "openai_compatible", "brave", "tavily", "searxng"]
KINDS = {**models.MODEL_KINDS, **SEARCH_KINDS}


class ProviderIn(BaseModel):
    kind: Kind
    name: str = Field(min_length=1, max_length=120)
    base_url: str = Field("", max_length=500)
    api_key: SecretStr | None = None


class ProviderPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    base_url: str | None = Field(None, max_length=500)
    api_key: SecretStr | None = None
    enabled: bool | None = None


def view_provider(p: Provider) -> dict[str, Any]:
    return {"id": p.id, "kind": p.kind, "name": p.name, "base_url": p.base_url or KINDS[p.kind]["base_url"], "enabled": p.enabled,
            "has_key": p.credential_enc is not None, "key_hint": p.credential_hint, "last_check": p.last_check,
            "purpose": "search" if p.kind in SEARCH_KINDS else "models"}


async def _check_base(url: str, user: User) -> None:
    # Local model servers live on private addresses. Only an administrator may point the server at them,
    # because another user could use such a request to reach internal services.
    if url:
        try:
            await check_url(url, allow_private=user.role == "admin")
        except AppError as e:
            if e.code != "host_not_found":
                raise


def _set_key(p: Provider, key: SecretStr | None) -> None:
    raw = key.get_secret_value().strip() if key else ""
    if raw:
        p.credential_enc, p.credential_hint = encrypt(raw), "…" + raw[-4:] if len(raw) >= 12 else "…"


@router.get("/provider-kinds")
async def provider_kinds(_: CurrentUser) -> list[dict[str, Any]]:
    return [{"kind": k, "base_url": v["base_url"], "needs_key": v["needs_key"], "purpose": "search" if k in SEARCH_KINDS else "models"} for k, v in KINDS.items()]


@router.get("/providers")
async def list_providers(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    return [view_provider(p) for p in (await db.scalars(select(Provider).where(Provider.owner_id == user.id).order_by(Provider.created_at))).all()]


@router.post("/providers", status_code=201)
async def add_provider(body: ProviderIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    spec = KINDS[body.kind]
    if spec["needs_key"] and not (body.api_key and body.api_key.get_secret_value().strip()):
        raise AppError("This provider needs an API key.", code="key_required")
    if not spec["base_url"] and not body.base_url:
        raise AppError("Enter the server address.", code="url_required")
    await _check_base(body.base_url or (spec["base_url"] if body.kind == "ollama" else ""), user)
    p = Provider(id=uuid.uuid4(), owner_id=user.id, kind=body.kind, name=body.name.strip(), base_url=body.base_url.strip().rstrip("/"))
    _set_key(p, body.api_key)
    db.add(p)
    audit(db, user.id, "provider.added", p.id, kind=p.kind)
    await db.commit()
    return view_provider(p)


@router.patch("/providers/{provider_id}")
async def patch_provider(provider_id: uuid.UUID, body: ProviderPatch, user: CurrentUser, db: DB) -> dict[str, Any]:
    p = await owned(db, Provider, provider_id, user)
    if body.base_url is not None and body.base_url.strip().rstrip("/") != p.base_url:
        await _check_base(body.base_url, user)
        p.base_url = body.base_url.strip().rstrip("/")
        # A stored key must not follow the provider to a new address without being entered again.
        if not body.api_key:
            p.credential_enc, p.credential_hint = None, ""
    if body.name:
        p.name = body.name.strip()
    if body.enabled is not None:
        p.enabled = body.enabled
    _set_key(p, body.api_key)
    audit(db, user.id, "provider.changed", p.id)
    await db.commit()
    return view_provider(p)


@router.delete("/providers/{provider_id}", status_code=204)
async def delete_provider(provider_id: uuid.UUID, user: CurrentUser, db: DB) -> None:
    p = await owned(db, Provider, provider_id, user)
    await db.delete(p)
    audit(db, user.id, "provider.deleted", provider_id)
    await db.commit()


@router.post("/providers/{provider_id}/test")
async def test_provider(provider_id: uuid.UUID, user: CurrentUser, db: DB) -> dict[str, Any]:
    """A real request to the provider: list its models, or run one search."""
    p = await owned(db, Provider, provider_id, user)
    started = time.monotonic()
    found: list[dict[str, Any]] = []
    try:
        if p.kind in SEARCH_KINDS:
            found = [{"id": r["title"]} for r in await search_with(p, "HYB AI connection test", 3)]
        else:
            adapter = models.make_adapter(p, 20)
            try:
                found = await adapter.list_models()
            finally:
                await adapter.close()
        ok, message = True, ""
    except AppError as e:
        ok, message = False, e.message
    p.last_check = {"ok": ok, "message": message, "latency_ms": int((time.monotonic() - started) * 1000), "at": datetime.now(UTC).isoformat()}
    await db.commit()
    return {**p.last_check, "models": found if p.kind not in SEARCH_KINDS else []}


class ModelIn(BaseModel):
    provider_id: uuid.UUID
    model: str = Field(min_length=1, max_length=200)
    label: str = Field("", max_length=200)
    capabilities: list[str] = Field(min_length=1)
    context_window: int = Field(32_000, ge=1000, le=10_000_000)
    max_output_tokens: int = Field(4096, ge=64, le=500_000)
    temperature: float | None = Field(None, ge=0, le=2)
    timeout_s: int = Field(120, ge=5, le=1200)
    max_retries: int = Field(2, ge=0, le=5)
    price_in: float | None = Field(None, ge=0, description="Per million input tokens")
    price_out: float | None = Field(None, ge=0, description="Per million output tokens")
    priority: int = Field(100, ge=0, le=1000)
    enabled: bool = True
    extra: dict[str, Any] = {}

    @field_validator("capabilities")
    @classmethod
    def known(cls, v: list[str]) -> list[str]:
        if bad := set(v) - set(CAPABILITIES):
            raise ValueError(f"unknown capability: {', '.join(sorted(bad))}")
        return [c for c in CAPABILITIES if c in v]


def view_model(m: ModelConfig, p: Provider) -> dict[str, Any]:
    return {"id": m.id, "provider_id": p.id, "provider_name": p.name, "provider_kind": p.kind, "available": m.enabled and p.enabled,
            **{k: getattr(m, k) for k in ModelIn.model_fields if k != "provider_id"}}


@router.get("/models")
async def list_models(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    rows = (await db.execute(select(ModelConfig, Provider).join(Provider, Provider.id == ModelConfig.provider_id).where(ModelConfig.owner_id == user.id)
                             .order_by(ModelConfig.priority, ModelConfig.created_at)))
    return [view_model(m, p) for m, p in rows]


@router.post("/models", status_code=201)
async def add_model(body: ModelIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    p = await owned(db, Provider, body.provider_id, user)
    if p.kind in SEARCH_KINDS:
        raise AppError("A search service has no models.")
    if await db.scalar(select(ModelConfig.id).where(ModelConfig.provider_id == p.id, ModelConfig.model == body.model)):
        raise Conflict("This model is already in the list.")
    m = ModelConfig(id=uuid.uuid4(), owner_id=user.id, **body.model_dump())
    db.add(m)
    await db.commit()
    return view_model(m, p)


@router.put("/models/{model_id}")
async def put_model(model_id: uuid.UUID, body: ModelIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    m = await owned(db, ModelConfig, model_id, user)
    p = await owned(db, Provider, m.provider_id, user)
    for k, v in body.model_dump(exclude={"provider_id"}).items():
        setattr(m, k, v)
    await db.commit()
    return view_model(m, p)


@router.delete("/models/{model_id}", status_code=204)
async def delete_model(model_id: uuid.UUID, user: CurrentUser, db: DB) -> None:
    await db.delete(await owned(db, ModelConfig, model_id, user))
    await db.commit()


@router.post("/models/{model_id}/test")
async def test_model(model_id: uuid.UUID, user: CurrentUser, db: DB) -> dict[str, Any]:
    """Sends one very short real request to this exact model, with no fallback."""
    m = await owned(db, ModelConfig, model_id, user)
    p = await owned(db, Provider, m.provider_id, user)
    started = time.monotonic()
    adapter = models.make_adapter(p, 60)
    answer = ""
    try:
        if "chat" in m.capabilities:
            async for piece in adapter.stream(ChatRequest(m.model, [Msg("user", "Reply with the single word: ready")], max_tokens=min(1024, m.max_output_tokens), temperature=m.temperature, extra=m.extra)):
                if isinstance(piece, Completion):
                    answer = piece.text.strip()[:200]
        elif "embeddings" in m.capabilities:
            vecs, _ = await adapter.embed(m.model, ["test"])
            answer = f"{len(vecs[0])} dimensions"
        elif "tts" in m.capabilities:
            audio, fmt = await adapter.speak(m.model, "Ready.", m.extra.get("voice", ""))
            answer = f"{len(audio)} bytes of {fmt}"
        else:
            raise AppError("Speech recognition is tested by uploading a recording.")
        return {"ok": True, "message": answer, "latency_ms": int((time.monotonic() - started) * 1000)}
    except AppError as e:
        return {"ok": False, "message": e.message, "latency_ms": int((time.monotonic() - started) * 1000)}
    finally:
        await adapter.close()


@router.get("/usage")
async def usage(user: CurrentUser, db: DB, days: int = 30) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 365)))
    u = UsageRecord
    mine = (u.owner_id == user.id, u.created_at >= since)
    cols = (func.count(), func.count().filter(u.status == "error"), func.coalesce(func.sum(u.input_tokens), 0), func.coalesce(func.sum(u.output_tokens), 0),
            func.sum(u.cost_estimate), func.count().filter(u.cost_estimate.is_(None), u.status == "ok"), func.avg(u.latency_ms).filter(u.status == "ok"))

    def row(r: Any) -> dict[str, Any]:
        return {"calls": r[0], "errors": r[1], "input_tokens": int(r[2]), "output_tokens": int(r[3]), "cost_estimate": r[4], "unpriced_calls": r[5],
                "avg_latency_ms": round(float(r[6])) if r[6] is not None else None}
    total = (await db.execute(select(*cols).where(*mine))).one()
    by_model = (await db.execute(select(u.provider, u.model, *cols).where(*mine).group_by(u.provider, u.model).order_by(func.count().desc()))).all()
    day = func.date_trunc("day", u.created_at)
    by_day = (await db.execute(select(day, func.sum(u.input_tokens + u.output_tokens), func.sum(u.cost_estimate)).where(*mine).group_by(day).order_by(day))).all()
    tasks = {s: n for s, n in (await db.execute(select(Task.status, func.count()).where(Task.owner_id == user.id, Task.created_at >= since).group_by(Task.status)))}
    ended = tasks.get("succeeded", 0) + tasks.get("failed", 0)
    return {"total": row(total), "by_model": [{"provider": r[0], "model": r[1], **row(r[2:])} for r in by_model],
            "by_day": [{"day": d.date().isoformat(), "tokens": int(t or 0), "cost_estimate": c} for d, t, c in by_day],
            "tasks": tasks, "task_success_rate": round(tasks.get("succeeded", 0) / ended, 3) if ended else None, "queue": await jobs.stats(db, user.id)}
