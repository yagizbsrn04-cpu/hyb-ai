"""Runs one agent: a bounded loop of model calls and tool calls that ends with a validated result."""
import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import select

from ..db import session
from ..errors import AppError, LimitReached
from ..models import AgentConfig
from ..providers import router
from ..providers.base import Msg, ToolSpec
from ..tools import builtin  # noqa: F401 - registers the tools
from ..tools.registry import REGISTRY, ToolContext, execute, simple_schema
from ..trust import RULES
from .definitions import AGENTS, AgentDef

SUBMIT = "submit_result"
Emit = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass
class ResolvedAgent:
    key: str
    name: str
    definition: AgentDef
    instructions: str
    tools: list[str]
    model_id: uuid.UUID | None
    enabled: bool = True
    custom: bool = False
    description: str = ""


@dataclass
class AgentResult:
    output: dict[str, Any]
    iterations: int
    models: list[str] = field(default_factory=list)


async def load_agents(owner_id: uuid.UUID) -> dict[str, ResolvedAgent]:
    """Built-in agents with the user's changes, plus the user's own agents."""
    out = {k: ResolvedAgent(k, a.name, a, a.instructions, list(a.tools), None, description=a.description) for k, a in AGENTS.items()}
    async with session() as db:
        rows = (await db.scalars(select(AgentConfig).where(AgentConfig.owner_id == owner_id))).all()
    for c in rows:
        base = AGENTS.get(c.base)
        if base is None:
            continue
        # A configuration can remove tools from its base agent but never add any.
        tools = [t for t in base.tools if c.tools is None or t in c.tools]
        extra = f"\n\nInstructions from the user for this agent:\n{c.instructions}" if c.instructions.strip() else ""
        out[c.key] = ResolvedAgent(c.key, c.name or base.name, base, base.instructions + extra, tools, c.model_id,
                                   c.enabled or base.internal, c.key not in AGENTS, c.description or base.description)
    return out


def _system(agent: ResolvedAgent, tools: bool) -> str:
    parts = [f"You are the {agent.name} of HYB AI.", agent.instructions, RULES]
    if tools:
        parts.append("Evidence from tools is numbered. Keep those exact numbers when you cite, like [3], and never invent one.")
    parts.append(f"When you are done, call {SUBMIT} exactly once. Say plainly in the result what you could not do or verify.")
    return "\n\n".join(parts)


async def run_agent(agent: ResolvedAgent, prompt: str, ctx: ToolContext, *, max_iterations: int, emit: Emit) -> AgentResult:
    allowed = {t for t in agent.tools if REGISTRY[t].permission in ctx.grants}
    schema = agent.definition.output
    submit = ToolSpec(SUBMIT, "Hand in your final result.", simple_schema(schema))
    specs = [REGISTRY[t].spec() for t in agent.tools if t in allowed] + [submit]
    messages = [Msg("user", prompt)]
    call = ctx.call
    call.model_id = agent.model_id
    # Tools that need another capability (vision, embeddings) choose their own model.
    ctx.call = router.CallContext(call.owner_id, "tool", call.task_id, call.step_key, None, call.budget)
    for i in range(1, max_iterations + 1):
        last = i == max_iterations
        if last and i > 1:
            messages.append(Msg("user", f"This is your last turn. Call {SUBMIT} now with what you have."))
        done = await router.chat(call, messages, system=_system(agent, bool(allowed)), tools=[submit] if last else specs)
        messages.append(Msg("assistant", done.text, tool_calls=done.tool_calls, raw=done.raw))
        if not done.tool_calls:
            if done.text.strip() and "report" in schema.model_fields and i > 1:
                # Some models answer in text instead of calling the tool. The answer is kept, without the extra fields.
                return AgentResult(schema.model_validate({"report": done.text}).model_dump(), i, call.used)
            messages.append(Msg("user", f"Hand in your result by calling {SUBMIT}."))
            continue
        final = next((c for c in done.tool_calls if c.name == SUBMIT), None)
        others = [c for c in done.tool_calls if c.name != SUBMIT]
        error = ""
        if final and not others:
            try:
                return AgentResult(schema.model_validate(_loosen(final.args)).model_dump(), i, call.used)
            except ValidationError as e:
                error = "Invalid result. " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:6])
                await emit("invalid_result", {"message": error[:300]})
        elif final:
            error = "Read the results of your other tool calls first, then submit."
        results = await asyncio.gather(*(_call(c.name, c.args, ctx, allowed, emit) for c in others))
        by_id = {c.id: text for c, text in zip(others, results, strict=True)}
        # Every call needs an answer, in the order the model made them.
        for c in done.tool_calls:
            messages.append(Msg("tool", by_id.get(c.id, error), tool_call_id=c.id, tool_name=c.name))
    raise LimitReached(f"{agent.name} did not finish within {max_iterations} turns.", code="iteration_limit")


def _loosen(args: dict[str, Any]) -> dict[str, Any]:
    """Models sometimes send a nested list or object as a JSON string."""
    out = {}
    for k, v in args.items():
        if isinstance(v, str) and v[:1] in "[{":
            try:
                v = json.loads(v)
            except ValueError:
                pass
        out[k] = v
    return out


async def _call(name: str, args: dict[str, Any], ctx: ToolContext, allowed: set[str], emit: Emit) -> str:
    shown = {k: (v if isinstance(v, (int, float, bool)) else str(v)[:300]) for k, v in args.items()}
    result, info = await execute(name, args, ctx, allowed)
    await emit("tool", {**info, "args": shown, "message": result.text[:200] if info["status"] != "ok" else ""})
    return result.text


async def structured(agent: ResolvedAgent, prompt: str, ctx: ToolContext, emit: Emit) -> BaseModel:
    """Run an internal agent and return its result as the schema's own type."""
    r = await run_agent(agent, prompt, ctx, max_iterations=3, emit=emit)
    try:
        return agent.definition.output.model_validate(r.output)
    except ValidationError as e:
        raise AppError("The agent returned an unusable result.") from e
