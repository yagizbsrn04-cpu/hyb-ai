"""Model selection, retries, fallback, usage recording and budgets.

A model is a candidate only when its configured capabilities cover the request. Fallback never leaves that set,
and it never happens after text has been shown, because the answer would then come from two models.
"""
import asyncio
import random
import time
import uuid
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any

import structlog
from opentelemetry import trace
from sqlalchemy import select

from ..db import session
from ..errors import LimitReached, NoModel, ProviderError
from ..models import ModelConfig, Provider, UsageRecord, User
from ..security import decrypt
from .anthropic import AnthropicAdapter
from .base import Adapter, ChatRequest, Completion, Msg, ToolSpec, Transcript
from .gemini import GeminiAdapter
from .openai_compat import OpenAIAdapter, OpenAICompatAdapter

log = structlog.get_logger()
tracer = trace.get_tracer("hyb")

MODEL_KINDS: dict[str, dict[str, Any]] = {
    "openai": {"adapter": OpenAIAdapter, "base_url": "https://api.openai.com/v1", "needs_key": True},
    "anthropic": {"adapter": AnthropicAdapter, "base_url": "https://api.anthropic.com", "needs_key": True},
    "gemini": {"adapter": GeminiAdapter, "base_url": "https://generativelanguage.googleapis.com", "needs_key": True},
    "huggingface": {"adapter": OpenAICompatAdapter, "base_url": "https://router.huggingface.co/v1", "needs_key": True},
    "ollama": {"adapter": OpenAICompatAdapter, "base_url": "http://localhost:11434/v1", "needs_key": False},
    "openai_compatible": {"adapter": OpenAICompatAdapter, "base_url": "", "needs_key": False},
}


def make_adapter(p: Provider, timeout: float = 120) -> Adapter:
    spec = MODEL_KINDS[p.kind]
    return spec["adapter"](p.base_url or spec["base_url"], decrypt(p.credential_enc) if p.credential_enc else None, timeout)


@dataclass
class Budget:
    """Shared by every model call in one task. Checked before each call, so one call can overshoot."""
    max_tokens: int
    max_cost: float
    tokens: int = 0
    cost: float = 0.0

    def check(self) -> None:
        if self.tokens >= self.max_tokens:
            raise LimitReached(f"The task reached its limit of {self.max_tokens:,} tokens.", code="token_limit")
        if self.cost >= self.max_cost:
            raise LimitReached(f"The task reached its estimated cost limit of {self.max_cost:g}.", code="cost_limit")


@dataclass
class CallContext:
    owner_id: uuid.UUID
    purpose: str
    task_id: uuid.UUID | None = None
    step_key: str | None = None
    model_id: uuid.UUID | None = None
    budget: Budget | None = None
    used: list[str] = field(default_factory=list)


Candidate = tuple[ModelConfig, Provider]


async def candidates(owner_id: uuid.UUID, need: set[str], preferred: uuid.UUID | None = None,
                     min_context: int = 0) -> list[Candidate]:
    """Capable models: the explicit choice, then the user's default for the capability, then by priority."""
    async with session() as db:
        user = await db.get(User, owner_id)
        rows = (await db.execute(
            select(ModelConfig, Provider).join(Provider, Provider.id == ModelConfig.provider_id)
            .where(ModelConfig.owner_id == owner_id, ModelConfig.enabled, Provider.enabled)
            .order_by(ModelConfig.priority, ModelConfig.created_at))).all()
    fit = [(m, p) for m, p in rows if need <= set(m.capabilities)]
    if not fit:
        raise NoModel(f"No enabled model supports: {', '.join(sorted(need))}. Add one in the Model Hub.")
    big = [c for c in fit if c[0].context_window >= min_context]
    if not big:
        raise NoModel("The input is too long for every suitable model.", code="context_too_long")
    defaults = (user.preferences.get("default_models") or {}) if user else {}
    key = next((k for k in ("vision", "embeddings", "stt", "tts") if k in need), "chat")
    default = defaults.get(key)
    if preferred and not any(m.id == preferred for m, _ in big):
        raise NoModel(f"The chosen model does not support this request ({', '.join(sorted(need))}).",
                      code="model_incapable")
    return sorted(big, key=lambda c: (c[0].id != preferred, str(c[0].id) != default))


def estimate_tokens(text: str) -> int:
    return len(text) // 4 + 1


def request_tokens(req: ChatRequest) -> int:
    n = estimate_tokens(req.system) + sum(estimate_tokens(m.text) + 1500 * len(m.images) for m in req.messages)
    return n + sum(estimate_tokens(t.description + str(t.parameters)) for t in req.tools)


async def _record(ctx: CallContext, m: ModelConfig, p: Provider, started: float, inp: int, out: int,
                  *, estimated: bool = False, error: str | None = None) -> None:
    cost = None
    if m.price_in is not None and m.price_out is not None:
        cost = (inp * m.price_in + out * m.price_out) / 1_000_000
    if ctx.budget:
        ctx.budget.tokens += inp + out
        ctx.budget.cost += cost or 0
    async with session() as db:
        db.add(UsageRecord(owner_id=ctx.owner_id, task_id=ctx.task_id, step_key=ctx.step_key, provider=p.name,
                           model=m.model, purpose=ctx.purpose, input_tokens=inp, output_tokens=out,
                           estimated=estimated, cost_estimate=cost, latency_ms=int((time.monotonic() - started) * 1000),
                           status="error" if error else "ok", error=error))
        await db.commit()


async def _backoff(attempt: int) -> None:
    await asyncio.sleep(min(20.0, 0.5 * 2**attempt) * (0.5 + random.random() / 2))


async def stream_chat(ctx: CallContext, messages: list[Msg], *, system: str = "", tools: list[ToolSpec] | None = None,
                      max_tokens: int | None = None, need: set[str] | None = None) -> AsyncGenerator[str | Completion]:
    required = {"chat"} | (need or set())
    if tools:
        required.add("tools")
    if any(m.images for m in messages):
        required.add("vision")
    probe = ChatRequest("", messages, system, tools or [])
    size = request_tokens(probe)
    options = await candidates(ctx.owner_id, required, ctx.model_id, min_context=size + 256)
    last: ProviderError | None = None
    for m, p in options:
        adapter = make_adapter(p, m.timeout_s)
        limit = min(max_tokens or m.max_output_tokens, m.max_output_tokens, max(256, m.context_window - size))
        req = ChatRequest(m.model, messages, system, tools or [], limit, m.temperature, m.extra)
        try:
            for attempt in range(m.max_retries + 1):
                if ctx.budget:
                    ctx.budget.check()
                started, shown, finished = time.monotonic(), "", False
                # Not the current-context form: a generator can be resumed and closed in different contexts.
                span = tracer.start_span("model.chat", attributes={"gen_ai.request.model": m.model, "hyb.purpose": ctx.purpose})
                try:
                    async for piece in adapter.stream(req):
                        if isinstance(piece, Completion):
                            guessed = not (piece.input_tokens or piece.output_tokens)
                            if guessed:
                                piece.input_tokens, piece.output_tokens = size, estimate_tokens(piece.text)
                            finished = True
                            await _record(ctx, m, p, started, piece.input_tokens, piece.output_tokens, estimated=guessed)
                            ctx.used.append(f"{p.name} / {m.model}")
                            yield piece
                            return
                        shown += piece
                        yield piece
                    raise ProviderError("The provider closed the stream early.", retryable=True)
                except ProviderError as e:
                    last = e
                    await _record(ctx, m, p, started, size if shown else 0, estimate_tokens(shown) if shown else 0,
                                  estimated=True, error=e.code)
                    log.warning("model_call_failed", model=m.model, code=e.code, attempt=attempt)
                    if shown:
                        raise
                    if not e.retryable or attempt == m.max_retries:
                        break
                    await _backoff(attempt)
                except (asyncio.CancelledError, GeneratorExit):
                    if not finished:
                        await asyncio.shield(_record(ctx, m, p, started, size, estimate_tokens(shown), estimated=True,
                                                     error="cancelled"))
                    raise
                finally:
                    span.end()
        finally:
            await adapter.close()
    assert last is not None
    raise last


async def chat(ctx: CallContext, messages: list[Msg], **kw: Any) -> Completion:
    async with aclosing(stream_chat(ctx, messages, **kw)) as pieces:
        async for piece in pieces:
            if isinstance(piece, Completion):
                return piece
    raise ProviderError("The provider returned nothing.")


async def _simple(ctx: CallContext, need: str, call: Any, *, only: uuid.UUID | None = None) -> tuple[Any, ModelConfig]:
    """Retry and fall back for the non-chat endpoints. call(adapter, model) returns (value, input_tokens)."""
    options = await candidates(ctx.owner_id, {need}, only or ctx.model_id)
    if only:
        options = options[:1]
    last: ProviderError | None = None
    for m, p in options:
        adapter = make_adapter(p, m.timeout_s)
        try:
            for attempt in range(m.max_retries + 1):
                if ctx.budget:
                    ctx.budget.check()
                started = time.monotonic()
                try:
                    value, tokens = await call(adapter, m)
                    await _record(ctx, m, p, started, tokens, 0, estimated=tokens == 0)
                    ctx.used.append(f"{p.name} / {m.model}")
                    return value, m
                except ProviderError as e:
                    last = e
                    await _record(ctx, m, p, started, 0, 0, error=e.code)
                    if not e.retryable or attempt == m.max_retries:
                        break
                    await _backoff(attempt)
        finally:
            await adapter.close()
    assert last is not None
    raise last


async def embed(ctx: CallContext, texts: list[str], *, query: bool = False,
                model_id: uuid.UUID | None = None) -> tuple[list[list[float]], ModelConfig]:
    async def call(a: Adapter, m: ModelConfig) -> tuple[list[list[float]], int]:
        vectors, tokens = await a.embed(m.model, texts, query=query)
        if len(vectors) != len(texts):
            raise ProviderError("The provider returned the wrong number of embeddings.")
        return vectors, tokens
    return await _simple(ctx, "embeddings", call, only=model_id)


async def transcribe(ctx: CallContext, audio: bytes, filename: str) -> tuple[Transcript, ModelConfig]:
    async def call(a: Adapter, m: ModelConfig) -> tuple[Transcript, int]:
        return await a.transcribe(m.model, audio, filename), 0
    return await _simple(ctx, "stt", call)


async def speak(ctx: CallContext, text: str, voice: str) -> tuple[tuple[bytes, str], ModelConfig]:
    async def call(a: Adapter, m: ModelConfig) -> tuple[tuple[bytes, str], int]:
        return await a.speak(m.model, text, voice or m.extra.get("voice", "")), 0
    return await _simple(ctx, "tts", call)
