"""Tool definitions, permission checks and the single entry point through which tools run."""
import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import structlog
from pydantic import BaseModel, ValidationError

from ..errors import AppError, LimitReached, ToolError
from ..models import AuditLog
from ..providers import router
from ..providers.base import ToolSpec
from ..sources import SourceBook

log = structlog.get_logger()


@dataclass
class ToolContext:
    owner_id: uuid.UUID
    task_id: uuid.UUID | None
    step_key: str | None
    file_ids: list[uuid.UUID]
    collection_ids: list[uuid.UUID] | None
    grants: set[str]
    book: SourceBook
    call: router.CallContext
    # URLs an agent may open: from the user's own words or from search results. An address that an injected
    # instruction makes up, with private data in its query string, is on neither list.
    urls: set[str] = field(default_factory=set)
    artifacts: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ToolResult:
    text: str
    data: Any = None


@dataclass
class Tool:
    id: str
    title: str
    description: str
    permission: str  # files, media, compute, web, code
    args: type[BaseModel]
    run: Callable[[ToolContext, Any], Awaitable[ToolResult]]
    timeout_s: int = 120
    output: str = "Text for the model, with numbered sources where they apply."

    def spec(self) -> ToolSpec:
        return ToolSpec(self.id, self.description, simple_schema(self.args))


REGISTRY: dict[str, Tool] = {}
# Always granted. "web" sends queries outside and "code" runs generated programs, so the user grants those per task.
BASE_GRANTS = {"files", "media", "compute"}


def tool(id_: str, title: str, description: str, permission: str, *, timeout_s: int = 120) -> Callable[..., Any]:
    def wrap(fn: Callable[[ToolContext, Any], Awaitable[ToolResult]]) -> Any:
        args = fn.__annotations__["a"]
        REGISTRY[id_] = Tool(id_, title, description, permission, args, fn, timeout_s)
        return fn
    return wrap


def simple_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON Schema without titles and $refs, which some providers reject."""
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def walk(n: Any, props: bool = False) -> Any:
        if isinstance(n, dict):
            if "$ref" in n:
                return walk(defs[n["$ref"].rsplit("/", 1)[-1]])
            return {k: walk(v, k == "properties" and not props) for k, v in n.items() if props or k not in ("title", "default")}
        return [walk(v) for v in n] if isinstance(n, list) else n
    return walk(raw)


async def execute(name: str, raw_args: dict[str, Any], ctx: ToolContext, allowed: set[str]) -> tuple[ToolResult, dict[str, Any]]:
    """Run one tool call. Failures come back as text so the model can react; limits and cancellation propagate."""
    started = time.monotonic()
    outcome = "ok"
    t = REGISTRY.get(name)
    try:
        if t is None or name not in allowed:
            raise ToolError(f"The tool {name} is not available to this agent.", code="tool_denied")
        if t.permission not in ctx.grants:
            raise ToolError(f"The user has not allowed '{t.permission}' tools for this task.", code="tool_denied")
        try:
            args = t.args.model_validate(raw_args)
        except ValidationError as e:
            problems = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'arguments'}: {x['msg']}" for x in e.errors()[:5])
            raise ToolError(f"Invalid arguments. {problems}", code="invalid_arguments") from None
        result = await asyncio.wait_for(t.run(ctx, args), t.timeout_s)
    except LimitReached:
        raise
    except TimeoutError:
        outcome, result = "timeout", ToolResult(f"Error: the tool did not finish within {t.timeout_s if t else 0} seconds.")
    except AppError as e:
        outcome, result = e.code, ToolResult(f"Error: {e.message}")
    except Exception as e:
        log.exception("tool_crashed", tool=name, kind=type(e).__name__)
        outcome, result = "internal_error", ToolResult("Error: the tool failed unexpectedly.")
    info = {"tool": name, "status": outcome, "duration_ms": int((time.monotonic() - started) * 1000)}
    if t and (t.permission in ("web", "code") or outcome == "tool_denied"):
        from ..db import session
        async with session() as db:
            db.add(AuditLog(actor_id=ctx.owner_id, action=f"tool.{name}", target=str(ctx.task_id or ""), detail=info))
            await db.commit()
    return result, info
