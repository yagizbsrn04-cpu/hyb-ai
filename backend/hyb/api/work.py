"""Tasks, workflows, agents, tools and long-term memory."""
import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select, update

from .. import isolate
from ..agents.definitions import AGENTS, WORKERS
from ..agents.engine import effective_limits, validate_graph
from ..agents.runner import load_agents
from ..config import get_settings
from ..db import session
from ..errors import AppError, Conflict, NotFound
from ..jobs import enqueue
from ..models import (
    AgentConfig,
    Collection,
    File,
    Memory,
    ModelConfig,
    Task,
    TaskEvent,
    TaskStep,
    UsageRecord,
    User,
    Workflow,
)
from ..rag import file_names
from ..tools.registry import REGISTRY, simple_schema
from .conversations import SSE_HEADERS, sse
from .deps import DB, CurrentUser, audit, owned
from .files import delete_files

router = APIRouter(tags=["work"])
ACTIVE = ("queued", "running")


class Limits(BaseModel):
    max_steps: int | None = Field(None, ge=1)
    max_iterations: int | None = Field(None, ge=2)
    max_parallel: int | None = Field(None, ge=1)
    max_seconds: int | None = Field(None, ge=30)
    max_tokens: int | None = Field(None, ge=1000)
    max_cost: float | None = Field(None, gt=0)


class TaskIn(BaseModel):
    objective: str = Field(min_length=3, max_length=20_000)
    title: str = Field("", max_length=200)
    file_ids: list[uuid.UUID] = Field([], max_length=50)
    collection_ids: list[uuid.UUID] = Field([], max_length=20)
    allow_web: bool = False
    allow_code: bool = False
    review: bool = True
    limits: Limits = Limits()


def view_task(t: Task) -> dict[str, Any]:
    return {k: getattr(t, k) for k in ("id", "kind", "workflow_id", "title", "objective", "status", "phase", "options", "limits", "file_ids", "result", "citations", "error",
                                       "created_at", "started_at", "finished_at")} | {"review": (t.state or {}).get("review"), "cancelling": t.cancel_requested and t.status in ACTIVE}


def view_step(s: TaskStep) -> dict[str, Any]:
    out = s.output or {}
    return {k: getattr(s, k) for k in ("key", "type", "agent", "title", "depends_on", "status", "attempts", "error", "started_at", "finished_at")} | {
        "revised": bool(s.spec.get("feedback")), "output": {k: v for k, v in out.items() if k != "sources"}, "sources": len(out.get("sources", []))}


async def _start(db: Any, user: User, task: Task, file_ids: list[uuid.UUID], collection_ids: list[uuid.UUID]) -> Task:
    active = await db.scalar(select(func.count()).select_from(Task).where(Task.owner_id == user.id, Task.status.in_(ACTIVE)))
    if active >= get_settings().max_active_tasks_per_user:
        raise Conflict(f"You already have {active} tasks in progress. Wait for one to finish or cancel one.", code="too_many_tasks")
    if task.options.get("code") and not isolate.code_execution_enabled():
        raise AppError("Code execution is off because the secure sandbox is not available on this server.", code="sandbox_unavailable")
    if len(await file_names(db, user.id, [str(i) for i in file_ids])) != len(set(file_ids)):
        raise NotFound("An attached file does not exist.")
    for i in collection_ids:
        await owned(db, Collection, i, user)
    task.file_ids, task.options = [str(i) for i in file_ids], {**task.options, "collection_ids": [str(i) for i in collection_ids]}
    db.add(task)
    await db.flush()
    await enqueue(db, "run_task", task.id, user.id)
    return task


@router.post("/tasks", status_code=201)
async def create_task(body: TaskIn, user: CurrentUser, db: DB, idempotency_key: Annotated[str | None, Header(max_length=100)] = None) -> dict[str, Any]:
    # The same key from the same user always means the same task, so a repeated request starts nothing new.
    task_id = uuid.uuid5(user.id, idempotency_key) if idempotency_key else uuid.uuid4()
    if idempotency_key and (old := await db.get(Task, task_id)):
        return view_task(old)
    t = Task(id=task_id, owner_id=user.id, kind="agent", title=body.title.strip() or " ".join(body.objective.split())[:100], objective=body.objective,
             options={"web": body.allow_web, "code": body.allow_code, "review": body.review}, limits=effective_limits(body.limits.model_dump()))
    await _start(db, user, t, body.file_ids, body.collection_ids)
    audit(db, user.id, "task.created", t.id, web=body.allow_web, code=body.allow_code)
    await db.commit()
    await db.refresh(t)
    return view_task(t)


@router.get("/tasks")
async def list_tasks(user: CurrentUser, db: DB, status: str = "", workflow_id: uuid.UUID | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 30, offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    where = [Task.owner_id == user.id]
    if status == "active":
        where.append(Task.status.in_(ACTIVE))
    elif status:
        where.append(Task.status == status)
    if workflow_id:
        where.append(Task.workflow_id == workflow_id)
    total = await db.scalar(select(func.count()).select_from(Task).where(*where))
    rows = (await db.scalars(select(Task).where(*where).order_by(Task.created_at.desc(), Task.id).limit(limit).offset(offset))).all()
    return {"items": [{k: v for k, v in view_task(t).items() if k not in ("result", "citations")} for t in rows], "total": total}


@router.get("/tasks/{task_id}")
async def get_task(task_id: uuid.UUID, user: CurrentUser, db: DB) -> dict[str, Any]:
    t = await owned(db, Task, task_id, user)
    steps = (await db.scalars(select(TaskStep).where(TaskStep.task_id == t.id).order_by(TaskStep.position))).all()
    u = UsageRecord
    use = (await db.execute(select(func.count(), func.coalesce(func.sum(u.input_tokens), 0), func.coalesce(func.sum(u.output_tokens), 0), func.sum(u.cost_estimate),
                                   func.count().filter(u.cost_estimate.is_(None), u.status == "ok")).where(u.task_id == t.id, u.owner_id == user.id))).one()
    files = await file_names(db, user.id, t.file_ids)
    made = (await db.scalars(select(File).where(File.task_id == t.id, File.owner_id == user.id).order_by(File.created_at))).all()
    return {**view_task(t), "steps": [view_step(s) for s in steps], "files": [{"id": f.id, "name": f.name, "kind": f.kind} for f in files],
            "artifacts": [{"id": f.id, "name": f.name, "kind": f.kind, "mime": f.mime} for f in made],
            "usage": {"calls": use[0], "input_tokens": int(use[1]), "output_tokens": int(use[2]), "cost_estimate": use[3], "unpriced_calls": use[4]}}


@router.get("/tasks/{task_id}/trace")
async def trace(task_id: uuid.UUID, user: CurrentUser, db: DB, after: int = 0) -> list[dict[str, Any]]:
    t = await owned(db, Task, task_id, user)
    return [_event(e) for e in (await db.scalars(select(TaskEvent).where(TaskEvent.task_id == t.id, TaskEvent.id > after).order_by(TaskEvent.id).limit(1000))).all()]


def _event(e: TaskEvent) -> dict[str, Any]:
    return {"id": e.id, "step": e.step_key, "type": e.type, "data": e.data, "at": e.created_at}


@router.get("/tasks/{task_id}/events")
async def events(task_id: uuid.UUID, request: Request, user: CurrentUser, db: DB, after: int = 0) -> StreamingResponse:
    """Live events. Clients that reconnect continue after the last id they saw."""
    await owned(db, Task, task_id, user)
    last = request.headers.get("last-event-id", "")
    start = int(last) if last.isdigit() else after
    await db.close()

    async def stream() -> AsyncIterator[str]:
        pos, idle = start, 0
        while True:
            async with session() as s:
                status = await s.scalar(select(Task.status).where(Task.id == task_id))
                rows = (await s.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id, TaskEvent.id > pos).order_by(TaskEvent.id).limit(200))).all()
            for e in rows:
                pos = e.id
                yield f"id: {e.id}\n" + sse(_event(e))
            if status not in ACTIVE and not rows:
                yield sse({"type": "end", "data": {"status": status}})
                return
            idle = 0 if rows else idle + 1
            if idle % 30 == 29:
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.5)
    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/tasks/{task_id}/cancel", status_code=202)
async def cancel(task_id: uuid.UUID, user: CurrentUser, db: DB) -> dict[str, Any]:
    t = await owned(db, Task, task_id, user)
    if t.status not in ACTIVE:
        raise Conflict("This task has already ended.")
    t.cancel_requested = True
    if t.status == "queued":
        t.status, t.finished_at = "cancelled", datetime.now(UTC)
        db.add(TaskEvent(task_id=t.id, type="done", data={"status": "cancelled"}))
    await db.commit()
    await db.refresh(t)
    return view_task(t)


@router.post("/tasks/{task_id}/retry", status_code=202)
async def retry(task_id: uuid.UUID, user: CurrentUser, db: DB) -> dict[str, Any]:
    """Runs only what is missing. Finished steps keep their results."""
    t = await owned(db, Task, task_id, user)
    if t.status not in ("failed", "cancelled"):
        raise Conflict("Only a failed or cancelled task can be retried.")
    await db.execute(update(TaskStep).where(TaskStep.task_id == t.id, TaskStep.status.in_(("failed", "skipped", "running")))
                     .values(status="pending", error=None, attempts=0, output=None, finished_at=None))
    t.status, t.phase, t.error, t.cancel_requested, t.finished_at = "queued", "queued", None, False, None
    db.add(TaskEvent(task_id=t.id, type="retry", data={}))
    await enqueue(db, "run_task", t.id, user.id)
    await db.commit()
    await db.refresh(t)
    return view_task(t)


@router.get("/tasks/{task_id}/export")
async def export_task(task_id: uuid.UUID, user: CurrentUser, db: DB) -> PlainTextResponse:
    t = await owned(db, Task, task_id, user)
    if not t.result:
        raise Conflict("This task has no result to export.")
    refs = "\n".join(f"{c['n']}. {c.get('title')}{', page ' + str(c['page']) if c.get('page') else ''} {c.get('url') or ''}".rstrip() for c in t.citations)
    return PlainTextResponse(f"# {t.title}\n\n{t.result}\n" + (f"\n## Sources\n\n{refs}\n" if refs else ""), media_type="text/markdown",
                             headers={"Content-Disposition": f'attachment; filename="task-{str(t.id)[:8]}.md"'})


@router.delete("/tasks/{task_id}", status_code=204)
async def delete_task(task_id: uuid.UUID, user: CurrentUser, db: DB) -> None:
    t = await owned(db, Task, task_id, user)
    if t.status == "running":
        raise Conflict("Cancel the task before deleting it.")
    made = list((await db.scalars(select(File).where(File.task_id == t.id, File.owner_id == user.id))).all())
    await delete_files(db, user, made)
    await db.delete(await owned(db, Task, task_id, user))
    audit(db, user.id, "task.deleted", task_id)
    await db.commit()


# Workflows

class Condition(BaseModel):
    left: str = Field(max_length=1000)
    op: Literal["contains", "not_contains", "equals", "gt", "lt", "not_empty"]
    right: str = Field("", max_length=1000)


class RunIf(BaseModel):
    step: str
    is_: bool = Field(alias="is")
    model_config = {"populate_by_name": True}


class Node(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,30}$")
    type: Literal["agent", "tool", "condition", "output"]
    title: str = Field(min_length=1, max_length=200)
    depends_on: list[str] = []
    run_if: RunIf | None = None
    agent: str | None = None
    instruction: str = Field("", max_length=20_000)
    tool: str | None = None
    args: dict[str, Any] = {}
    condition: Condition | None = None
    template: str = Field("", max_length=20_000)


class InputDef(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,30}$")
    label: str = Field("", max_length=200)
    required: bool = True


class Graph(BaseModel):
    inputs: list[InputDef] = Field([], max_length=20)
    nodes: list[Node] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def consistent(self) -> "Graph":
        kinds = {n.id: n.type for n in self.nodes}
        if "input" in kinds:
            raise ValueError("a step cannot be called 'input'")
        for n in self.nodes:
            if n.type == "agent" and not (n.agent and n.instruction.strip()):
                raise ValueError(f"step {n.id} needs an agent and an instruction")
            if n.type == "tool" and n.tool not in REGISTRY:
                raise ValueError(f"step {n.id} needs an existing tool")
            if n.type == "condition" and n.condition is None:
                raise ValueError(f"step {n.id} needs a condition")
            if n.run_if:
                if kinds.get(n.run_if.step) != "condition":
                    raise ValueError(f"step {n.id} must refer to a condition step")
                if n.run_if.step not in n.depends_on:
                    n.depends_on.append(n.run_if.step)
        try:
            validate_graph([(n.id, n.depends_on) for n in self.nodes])
        except AppError as e:
            raise ValueError(e.message) from None
        return self


class WorkflowIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=2000)
    graph: Graph


def view_workflow(w: Workflow) -> dict[str, Any]:
    return {k: getattr(w, k) for k in ("id", "name", "description", "graph", "created_at", "updated_at")}


async def _check_agents(user: User, g: Graph) -> None:
    known = {k for k, a in (await load_agents(user.id)).items() if not a.definition.internal}
    if bad := {n.agent for n in g.nodes if n.type == "agent"} - known:
        raise AppError(f"These agents do not exist: {', '.join(sorted(str(b) for b in bad))}.", code="unknown_agent", status=422)


@router.get("/workflows")
async def list_workflows(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    return [view_workflow(w) for w in (await db.scalars(select(Workflow).where(Workflow.owner_id == user.id).order_by(Workflow.updated_at.desc()))).all()]


@router.post("/workflows", status_code=201)
async def add_workflow(body: WorkflowIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    await _check_agents(user, body.graph)
    w = Workflow(id=uuid.uuid4(), owner_id=user.id, name=body.name, description=body.description, graph=body.graph.model_dump(by_alias=True))
    db.add(w)
    await db.commit()
    await db.refresh(w)
    return view_workflow(w)


@router.get("/workflows/{workflow_id}")
async def get_workflow(workflow_id: uuid.UUID, user: CurrentUser, db: DB) -> dict[str, Any]:
    return view_workflow(await owned(db, Workflow, workflow_id, user))


@router.put("/workflows/{workflow_id}")
async def put_workflow(workflow_id: uuid.UUID, body: WorkflowIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    w = await owned(db, Workflow, workflow_id, user)
    await _check_agents(user, body.graph)
    w.name, w.description, w.graph = body.name, body.description, body.graph.model_dump(by_alias=True)
    await db.commit()
    await db.refresh(w)
    return view_workflow(w)


@router.delete("/workflows/{workflow_id}", status_code=204)
async def delete_workflow(workflow_id: uuid.UUID, user: CurrentUser, db: DB) -> None:
    await db.delete(await owned(db, Workflow, workflow_id, user))
    await db.commit()


class RunIn(BaseModel):
    inputs: dict[str, str] = {}
    file_ids: list[uuid.UUID] = Field([], max_length=50)
    collection_ids: list[uuid.UUID] = Field([], max_length=20)
    allow_web: bool = False
    allow_code: bool = False
    limits: Limits = Limits()


@router.post("/workflows/{workflow_id}/run", status_code=201)
async def run_workflow(workflow_id: uuid.UUID, body: RunIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    w = await owned(db, Workflow, workflow_id, user)
    g = Graph.model_validate(w.graph)
    if missing := [i.label or i.name for i in g.inputs if i.required and not body.inputs.get(i.name, "").strip()]:
        raise AppError(f"Fill in: {', '.join(missing)}.", code="missing_input", status=422)
    # Checked before starting, so that a run does not fail halfway for a missing permission.
    for n in g.nodes:
        need = REGISTRY[n.tool].permission if n.type == "tool" and n.tool else "web" if n.agent == "research" else ""
        if (need == "web" and not body.allow_web) or (need == "code" and not body.allow_code):
            raise AppError(f"The step '{n.title}' needs permission: {need}.", code="permission_needed", status=422)
    given = ", ".join(f"{k}: {v[:200]}" for k, v in body.inputs.items())
    t = Task(id=uuid.uuid4(), owner_id=user.id, kind="workflow", workflow_id=w.id, title=w.name, objective=f"{w.name}. {w.description}\n{given}".strip(),
             options={"web": body.allow_web, "code": body.allow_code, "inputs": {i.name: body.inputs.get(i.name, "") for i in g.inputs}}, limits=effective_limits(body.limits.model_dump()))
    await _start(db, user, t, body.file_ids, body.collection_ids)
    for i, n in enumerate(g.nodes):
        db.add(TaskStep(task_id=t.id, key=n.id, position=i, type=n.type, agent=n.agent if n.type == "agent" else None, title=n.title, depends_on=n.depends_on,
                        spec=json.loads(n.model_dump_json(by_alias=True, include={"instruction", "tool", "args", "condition", "template", "run_if"}))))
    await db.commit()
    await db.refresh(t)
    return view_task(t)


# Agents and tools

class AgentIn(BaseModel):
    name: str = Field("", max_length=120)
    description: str = Field("", max_length=500)
    instructions: str = Field("", max_length=10_000)
    tools: list[str] | None = None
    model_id: uuid.UUID | None = None
    enabled: bool = True


class CustomAgentIn(AgentIn):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    base: str


@router.get("/tools")
async def list_tools(_: CurrentUser) -> list[dict[str, Any]]:
    off = not isolate.code_execution_enabled()
    return [{"id": t.id, "title": t.title, "description": t.description, "permission": t.permission, "timeout_s": t.timeout_s, "input_schema": simple_schema(t.args),
             "output": t.output, "available": not (t.permission == "code" and off)} for t in REGISTRY.values()]


@router.get("/agents")
async def list_agents(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    resolved = await load_agents(user.id)
    rows = {c.key: c for c in (await db.scalars(select(AgentConfig).where(AgentConfig.owner_id == user.id))).all()}
    runs = {k: (n, ok) for k, n, ok in (await db.execute(select(TaskStep.agent, func.count(), func.count().filter(TaskStep.status == "succeeded"))
            .join(Task, Task.id == TaskStep.task_id).where(Task.owner_id == user.id, TaskStep.agent.is_not(None), TaskStep.status.in_(("succeeded", "failed"))).group_by(TaskStep.agent)))}
    return [{"key": k, "base": a.definition.key, "name": a.name, "description": a.description, "builtin_instructions": a.definition.instructions,
             "instructions": rows[k].instructions if k in rows else "", "tools": a.tools, "available_tools": a.definition.tools, "model_id": a.model_id, "enabled": a.enabled,
             "internal": a.definition.internal, "custom": a.custom, "result_fields": list(a.definition.output.model_fields), "runs": runs.get(k, (0, 0))[0], "succeeded": runs.get(k, (0, 0))[1]}
            for k, a in resolved.items()]


async def _save_agent(db: Any, user: User, key: str, base: str, body: AgentIn) -> None:
    if body.tools is not None and (extra := set(body.tools) - set(AGENTS[base].tools)):
        raise AppError(f"This kind of agent may not use: {', '.join(sorted(extra))}.", code="tool_not_allowed", status=422)
    if body.model_id:
        m = await owned(db, ModelConfig, body.model_id, user)
        if not {"chat", "tools"} <= set(m.capabilities):
            raise AppError("Agents need a model that supports chat and tools.", code="model_incapable", status=422)
    if AGENTS[base].internal and key in AGENTS and not body.enabled and key != "quality":
        raise AppError("Tasks cannot run without this agent.", status=422)
    row = await db.scalar(select(AgentConfig).where(AgentConfig.owner_id == user.id, AgentConfig.key == key))
    if row is None:
        row = AgentConfig(id=uuid.uuid4(), owner_id=user.id, key=key, base=base)
        db.add(row)
    for k, v in body.model_dump(include=set(AgentIn.model_fields)).items():
        setattr(row, k, v)
    audit(db, user.id, "agent.changed", key)
    await db.commit()


@router.put("/agents/{key}", status_code=204)
async def put_agent(key: str, body: AgentIn, user: CurrentUser, db: DB) -> None:
    row = await db.scalar(select(AgentConfig).where(AgentConfig.owner_id == user.id, AgentConfig.key == key))
    if key not in AGENTS and row is None:
        raise NotFound("This agent does not exist.")
    await _save_agent(db, user, key, row.base if row else key, body)


@router.post("/agents", status_code=201)
async def add_agent(body: CustomAgentIn, user: CurrentUser, db: DB) -> dict[str, str]:
    if body.base not in WORKERS:
        raise AppError("Base the agent on one of the specialists.", status=422)
    if body.key in AGENTS or await db.scalar(select(AgentConfig.id).where(AgentConfig.owner_id == user.id, AgentConfig.key == body.key)):
        raise Conflict("An agent with this id already exists.")
    if not body.name.strip():
        raise AppError("Give the agent a name.", status=422)
    await _save_agent(db, user, body.key, body.base, body)
    return {"key": body.key}


@router.delete("/agents/{key}", status_code=204)
async def delete_agent(key: str, user: CurrentUser, db: DB) -> None:
    """Deletes a custom agent, or resets a built-in one."""
    row = await db.scalar(select(AgentConfig).where(AgentConfig.owner_id == user.id, AgentConfig.key == key))
    if row:
        await db.delete(row)
        await db.commit()


class AgentTestIn(BaseModel):
    prompt: str = Field(min_length=3, max_length=5000)
    file_ids: list[uuid.UUID] = Field([], max_length=20)
    allow_web: bool = False
    allow_code: bool = False


@router.post("/agents/{key}/test", status_code=201)
async def test_agent(key: str, body: AgentTestIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    """Runs the agent alone, as a task with one step, so the full trace is available."""
    agent = (await load_agents(user.id)).get(key)
    if agent is None or agent.definition.internal:
        raise NotFound("Only specialists can be tested on their own.")
    t = Task(id=uuid.uuid4(), owner_id=user.id, kind="workflow", title=f"Test: {agent.name}", objective=body.prompt,
             options={"web": body.allow_web, "code": body.allow_code}, limits=effective_limits({}))
    await _start(db, user, t, body.file_ids, [])
    db.add(TaskStep(task_id=t.id, key="test", position=0, type="agent", agent=key, title=agent.name, spec={"instruction": body.prompt}))
    await db.commit()
    await db.refresh(t)
    return view_task(t)


# Long-term memory

class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    expires_at: datetime | None = None
    source: Literal["user", "chat"] = "user"


def view_memory(m: Memory) -> dict[str, Any]:
    return {k: getattr(m, k) for k in ("id", "content", "source", "expires_at", "last_used_at", "created_at")}


@router.get("/memories")
async def list_memories(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    return [view_memory(m) for m in (await db.scalars(select(Memory).where(Memory.owner_id == user.id).order_by(Memory.created_at.desc()))).all()]


@router.post("/memories", status_code=201)
async def add_memory(body: MemoryIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    if (await db.scalar(select(func.count()).select_from(Memory).where(Memory.owner_id == user.id)) or 0) >= 500:
        raise Conflict("You have reached the limit of 500 memories. Delete some first.")
    m = Memory(id=uuid.uuid4(), owner_id=user.id, **body.model_dump())
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return view_memory(m)


@router.put("/memories/{memory_id}")
async def put_memory(memory_id: uuid.UUID, body: MemoryIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    m = await owned(db, Memory, memory_id, user)
    m.content, m.expires_at = body.content, body.expires_at
    await db.commit()
    await db.refresh(m)
    return view_memory(m)


@router.delete("/memories/{memory_id}", status_code=204)
async def delete_memory(memory_id: uuid.UUID, user: CurrentUser, db: DB) -> None:
    await db.delete(await owned(db, Memory, memory_id, user))
    await db.commit()


@router.delete("/memories", status_code=204)
async def clear_memories(user: CurrentUser, db: DB) -> None:
    from sqlalchemy import delete
    await db.execute(delete(Memory).where(Memory.owner_id == user.id))
    audit(db, user.id, "memory.cleared")
    await db.commit()
