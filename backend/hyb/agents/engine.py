"""Task execution as a state machine over persisted steps.

    queued -> planning -> running -> reviewing -> (running) -> writing -> succeeded
                 \\___________\\____________\\__________________\\-> failed | cancelled

All state lives in the database. A run that is interrupted continues from its last finished step.
"""
import asyncio
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any, cast

import structlog
from sqlalchemy import func, select, update

from ..config import get_settings
from ..db import session
from ..errors import AppError, LimitReached, ProviderError
from ..models import File, Task, TaskEvent, TaskStep, UsageRecord, User
from ..providers import router
from ..providers.base import Msg
from ..sources import SourceBook, StepSources, verify
from ..tools.registry import BASE_GRANTS, REGISTRY, ToolContext, execute
from ..tools.web import urls_in
from ..trust import RULES, external
from .definitions import Plan, Review, Triage
from .runner import ResolvedAgent, load_agents, run_agent, structured

log = structlog.get_logger()
TERMINAL = {"succeeded", "failed", "skipped"}
STEP_ATTEMPTS = 2


class Cancelled(Exception):
    pass


def effective_limits(asked: dict[str, Any]) -> dict[str, Any]:
    """The user's limits, never above the server's."""
    s = get_settings()
    ceiling = {"max_steps": s.max_task_steps, "max_iterations": s.max_agent_iterations, "max_parallel": s.max_parallel_steps,
               "max_seconds": s.max_task_seconds, "max_tokens": s.max_task_tokens, "max_cost": s.max_task_cost}
    return {k: min(asked.get(k) or v, v) for k, v in ceiling.items()}


def validate_graph(steps: list[tuple[str, list[str]]]) -> None:
    ids = [i for i, _ in steps]
    if len(set(ids)) != len(ids):
        raise AppError("Two steps have the same id.", code="invalid_plan")
    done: set[str] = set()
    left = dict(steps)
    for i, deps in steps:
        if unknown := set(deps) - set(ids):
            raise AppError(f"Step {i} depends on {', '.join(sorted(unknown))}, which does not exist.", code="invalid_plan")
    while left:
        ready = [i for i, deps in left.items() if set(deps) <= done]
        if not ready:
            raise AppError(f"These steps depend on each other in a circle: {', '.join(left)}.", code="invalid_plan")
        for i in ready:
            done.add(i)
            del left[i]


_TEMPLATE = re.compile(r"\{\{\s*([a-zA-Z][\w]*)(?:\.([\w.]+))?\s*\}\}")


class Run:
    def __init__(self, task: Task, agents: dict[str, ResolvedAgent], language: str):
        self.task, self.agents, self.language = task, agents, language
        self.limits = effective_limits(task.limits)
        self.budget = router.Budget(self.limits["max_tokens"], self.limits["max_cost"])
        self.book = SourceBook()
        self.grants = BASE_GRANTS | {g for g in ("web", "code") if task.options.get(g)}
        # Only the user's own words can authorise an address.
        self.urls = urls_in(task.objective + " " + " ".join(str(v) for v in (task.options.get("inputs") or {}).values()))
        self.started = time.monotonic()

    # Persistence

    async def event(self, type_: str, data: dict[str, Any] | None = None, step: str | None = None) -> None:
        async with session() as db:
            db.add(TaskEvent(task_id=self.task.id, step_key=step, type=type_, data=data or {}))
            await db.commit()

    async def save(self, **values: Any) -> None:
        async with session() as db:
            await db.execute(update(Task).where(Task.id == self.task.id).values(**values, updated_at=func.now()))
            await db.commit()
        for k, v in values.items():
            setattr(self.task, k, v)

    async def phase(self, name: str) -> None:
        await self.save(phase=name)
        await self.event("phase", {"phase": name})

    async def steps(self) -> list[TaskStep]:
        async with session() as db:
            return list((await db.scalars(select(TaskStep).where(TaskStep.task_id == self.task.id).order_by(TaskStep.position))).all())

    async def save_step(self, step: TaskStep, **values: Any) -> None:
        async with session() as db:
            await db.execute(update(TaskStep).where(TaskStep.id == step.id).values(**values))
            await db.commit()
        for k, v in values.items():
            setattr(step, k, v)

    async def add_steps(self, rows: list[dict[str, Any]]) -> None:
        async with session() as db:
            db.add_all(TaskStep(task_id=self.task.id, position=i, **r) for i, r in enumerate(rows))
            await db.commit()

    async def check(self) -> None:
        async with session() as db:
            cancel = await db.scalar(select(Task.cancel_requested).where(Task.id == self.task.id))
        if cancel or cancel is None:
            raise Cancelled
        if time.monotonic() - self.started > self.limits["max_seconds"]:
            raise LimitReached(f"The task reached its limit of {self.limits['max_seconds']} seconds.", code="time_limit")

    def tool_context(self, purpose: str, step: str | None = None) -> ToolContext:
        call = router.CallContext(self.task.owner_id, purpose, self.task.id, step, None, self.budget)
        cols = [uuid.UUID(c) for c in self.task.options.get("collection_ids") or []]
        return ToolContext(self.task.owner_id, self.task.id, step, [uuid.UUID(f) for f in self.task.file_ids], cols, self.grants, StepSources(self.book), call, self.urls)

    # Planning

    async def inventory(self) -> str:
        from ..tools.builtin import visible_files
        files = await visible_files(self.tool_context("tool"))
        listing = "\n".join(f"- {f.name} (id {f.id}, {f.kind}, {f.status})" for f in files[:60]) or "none"
        return external("file inventory", listing)

    def roster(self) -> dict[str, ResolvedAgent]:
        def usable(a: ResolvedAgent) -> bool:
            return a.enabled and not a.definition.internal and any(REGISTRY[t].permission in self.grants for t in a.tools)
        return {k: a for k, a in self.agents.items() if usable(a) and not (a.definition.key == "research" and "web" not in self.grants)}

    async def plan(self) -> None:
        await self.phase("planning")
        roster = self.roster()
        if not roster:
            raise AppError("Every agent that could work on this task is turned off.", code="no_agents")
        team = "\n".join(f"- {k}: {a.description}" for k, a in roster.items())
        permits = f"Web access: {'yes' if 'web' in self.grants else 'no'}. Running code: {'yes' if 'code' in self.grants else 'no'}."
        base = f"Objective from the user:\n{self.task.objective}\n\nFiles:\n{await self.inventory()}\n\n{permits}\n\nAvailable specialists:\n{team}"
        history = await self.past_tasks()
        triage = cast(Triage, await structured(self.agents["orchestrator"], base + history, self.tool_context("orchestrate"), self.event))
        chosen = [a for a in triage.agents if a in roster]
        await self.event("triage", {"complexity": triage.complexity, "agents": chosen})
        state = {**self.task.state, "brief": triage.instruction}
        if triage.complexity == "simple" and len(chosen) == 1:
            rows = [{"key": "main", "type": "agent", "agent": chosen[0], "title": self.task.title,
                     "spec": {"instruction": self.task.objective + "\n\n" + triage.instruction}, "depends_on": []}]
        else:
            rows = await self.make_plan(base, triage, roster)
        await self.add_steps(rows)
        await self.save(state=state)
        await self.event("plan", {"steps": [{"id": r["key"], "agent": r["agent"], "title": r["title"], "depends_on": r["depends_on"]} for r in rows]})

    async def make_plan(self, base: str, triage: Triage, roster: dict[str, ResolvedAgent]) -> list[dict[str, Any]]:
        prompt = (f"{base}\n\nThe orchestrator suggests: {', '.join(triage.agents)}.\nThe result must contain: {triage.instruction}\n"
                  f"Use at most {self.limits['max_steps']} steps. The agent of a step must be one of: {', '.join(roster)}.")
        problem = ""
        for _ in range(2):
            plan = cast(Plan, await structured(self.agents["planner"], prompt + problem, self.tool_context("plan"), self.event))
            try:
                if len(plan.steps) > self.limits["max_steps"]:
                    raise AppError(f"The plan has {len(plan.steps)} steps. The limit is {self.limits['max_steps']}.")
                if bad := {s.agent for s in plan.steps} - set(roster):
                    raise AppError(f"These agents do not exist or are not available: {', '.join(sorted(bad))}.")
                validate_graph([(s.id, s.depends_on) for s in plan.steps])
            except AppError as e:
                problem = f"\n\nYour previous plan was rejected: {e.message}"
                await self.event("plan_rejected", {"message": e.message})
                continue
            return [{"key": s.id, "type": "agent", "agent": s.agent, "title": s.title, "spec": {"instruction": s.instruction}, "depends_on": s.depends_on}
                    for s in plan.steps]
        raise AppError("No valid plan could be made for this task. Try rephrasing the objective.", code="invalid_plan")

    async def past_tasks(self) -> str:
        """Episodic memory: short notes on similar finished tasks, when the user allows it."""
        from ..rag import terms_query
        async with session() as db:
            user = await db.get(User, self.task.owner_id)
            if not user or not (user.preferences.get("memory") or {}).get("tasks", False):
                return ""
            tq = terms_query(self.task.objective)
            if not tq:
                return ""
            vec, q = func.to_tsvector("simple", Task.objective), func.to_tsquery("simple", tq)
            rows = (await db.scalars(select(Task).where(Task.owner_id == self.task.owner_id, Task.status == "succeeded", Task.id != self.task.id, vec.op("@@")(q))
                                     .order_by(func.ts_rank(vec, q).desc()).limit(3))).all()
        if not rows:
            return ""
        return "\n\nSimilar earlier tasks, for orientation only:\n" + external("task history", "\n".join(f"- {t.objective[:200]} => {(t.result or '')[:300]}" for t in rows))

    # Executing steps

    async def run_steps(self) -> None:
        steps = await self.steps()
        by_key = {s.key: s for s in steps}
        for s in steps:
            for item in (s.output or {}).get("sources", []):
                self.book.items.setdefault(item["n"], item)
            if s.status == "running":
                await self.save_step(s, status="pending")
        running: dict[asyncio.Task[None], TaskStep] = {}
        try:
            while True:
                await self.check()
                for s in steps:
                    if s.status != "pending" or len(running) >= self.limits["max_parallel"]:
                        continue
                    deps = [by_key[d] for d in s.depends_on]
                    if any(d.status not in TERMINAL for d in deps):
                        continue
                    if reason := self.skip_reason(s, deps, by_key):
                        await self.save_step(s, status="skipped", error=reason, finished_at=datetime.now(UTC))
                        await self.event("step", {"status": "skipped", "message": reason}, s.key)
                        continue
                    await self.save_step(s, status="running", started_at=datetime.now(UTC), attempts=s.attempts + 1, error=None)
                    await self.event("step", {"status": "running", "title": s.title, "agent": s.agent}, s.key)
                    running[asyncio.create_task(self.run_step(s, by_key))] = s
                if not running:
                    if all(s.status in TERMINAL for s in steps):
                        return
                    continue
                done, _ = await asyncio.wait(running, timeout=1.0, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    running.pop(t)
                    t.result()
        finally:
            for t in running:
                t.cancel()
            await asyncio.gather(*running, return_exceptions=True)

    def skip_reason(self, s: TaskStep, deps: list[TaskStep], by_key: dict[str, TaskStep]) -> str | None:
        if bad := [d.key for d in deps if d.status == "failed"]:
            return f"Needs the failed step {', '.join(bad)}"
        if cond := s.spec.get("run_if"):
            source = by_key[cond["step"]]
            if source.status != "succeeded" or bool((source.output or {}).get("result")) != cond["is"]:
                return "The condition was not met"
        if deps and all(d.status == "skipped" for d in deps):
            return "All earlier steps were skipped"
        return None

    async def run_step(self, s: TaskStep, by_key: dict[str, TaskStep]) -> None:
        async def emit(type_: str, data: dict[str, Any]) -> None:
            await self.event(type_, data, s.key)
        while True:
            ctx = self.tool_context("agent", s.key)
            try:
                if s.type == "agent":
                    out = await self.agent_step(s, by_key, ctx, emit)
                elif s.type == "tool":
                    args = {k: self.render(v, by_key) if isinstance(v, str) else v for k, v in (s.spec.get("args") or {}).items()}
                    result, info = await execute(s.spec["tool"], args, ctx, {s.spec["tool"]})
                    await emit("tool", info)
                    if info["status"] != "ok":
                        raise AppError(result.text.removeprefix("Error: "), code=info["status"])
                    out = {"report": result.text}
                elif s.type == "condition":
                    out = {"result": self.condition(s.spec["condition"], by_key)}
                    out["report"] = "yes" if out["result"] else "no"
                else:
                    out = {"report": self.render(s.spec.get("template", ""), by_key)}
                text, cited, bad = verify(out.get("report", ""), self.book)
                if bad:
                    await emit("citations_removed", {"numbers": bad})
                # Keep what this step found, and what it cites from earlier steps.
                new = [self.book.items[n] for n in sorted(ctx.book.mine)] if isinstance(ctx.book, StepSources) else []
                sources = {c["n"]: c for c in [*new, *cited]}
                out |= {"report": text, "sources": list(sources.values()), "artifacts": ctx.artifacts}
                await self.save_step(s, status="succeeded", output=out, finished_at=datetime.now(UTC))
                await emit("step", {"status": "succeeded"})
                return
            except (LimitReached, asyncio.CancelledError) as e:
                if isinstance(e, LimitReached) and e.code == "iteration_limit":
                    await self.fail_step(s, e.message, emit)
                    return
                raise
            except AppError as e:
                if isinstance(e, ProviderError) and e.retryable and s.attempts < STEP_ATTEMPTS:
                    await self.save_step(s, attempts=s.attempts + 1)
                    await emit("step", {"status": "retrying", "message": e.message})
                    await asyncio.sleep(2)
                    continue
                await self.fail_step(s, e.message, emit)
                return
            except Exception as e:
                log.exception("step_crashed", task_id=str(self.task.id), step=s.key)
                await self.fail_step(s, f"Internal error ({type(e).__name__}).", emit)
                return

    async def fail_step(self, s: TaskStep, message: str, emit: Any) -> None:
        await self.save_step(s, status="failed", error=message, finished_at=datetime.now(UTC))
        await emit("step", {"status": "failed", "message": message})

    async def agent_step(self, s: TaskStep, by_key: dict[str, TaskStep], ctx: ToolContext, emit: Any) -> dict[str, Any]:
        agent = self.agents.get(s.agent or "")
        if agent is None or not agent.enabled:
            raise AppError(f"The agent {s.agent} is turned off or was deleted.", code="agent_unavailable")
        parts = [f"Your step: {s.title}\n{self.render(s.spec['instruction'], by_key)}", f"Overall objective, for context: {self.task.objective}",
                 f"Files:\n{await self.inventory()}"]
        # Results of other agents can carry text from files and websites, so they are passed on as external content.
        for d in s.depends_on:
            if by_key[d].status == "succeeded":
                parts.append(f"Result of the step '{by_key[d].title}':\n" + external(f"step {d}", (by_key[d].output or {}).get("report", "")[:12_000]))
        if feedback := s.spec.get("feedback"):
            parts.append("A reviewer found problems in your previous result. Fix them:\n" + "\n".join(f"- {f}" for f in feedback)
                         + "\nPrevious result:\n" + external("previous result", s.spec.get("previous", "")[:12_000]))
        parts.append(f"Write in the language of the objective. If that is unclear, use: {self.language}.")
        result = await run_agent(agent, "\n\n".join(parts), ctx, max_iterations=self.limits["max_iterations"], emit=emit)
        return {**result.output, "models": sorted(set(result.models)), "iterations": result.iterations}

    def value(self, name: str, path: str | None, by_key: dict[str, TaskStep]) -> Any:
        if name == "input":
            return (self.task.options.get("inputs") or {}).get(path or "", "")
        if name not in by_key:
            return ""
        cur: Any = by_key[name].output or {}
        for part in (path or "report").split("."):
            cur = cur.get(part, "") if isinstance(cur, dict) else ""
        return cur

    def render(self, text: str, by_key: dict[str, TaskStep]) -> str:
        return _TEMPLATE.sub(lambda m: str(self.value(m.group(1), m.group(2), by_key)), text)

    def condition(self, c: dict[str, Any], by_key: dict[str, TaskStep]) -> bool:
        left, right, op = self.render(c["left"], by_key).strip(), self.render(c.get("right", ""), by_key).strip(), c["op"]
        if op in ("gt", "lt"):
            try:
                a, b = float(left), float(right)
            except ValueError:
                raise AppError(f"The condition compares numbers, but got '{left[:60]}' and '{right[:60]}'.", code="bad_condition") from None
            return a > b if op == "gt" else a < b
        return {"contains": right.lower() in left.lower(), "not_contains": right.lower() not in left.lower(),
                "equals": left.lower() == right.lower(), "not_empty": bool(left)}[op]

    # Review and final answer

    async def review(self, steps: list[TaskStep]) -> bool:
        """Returns True when steps were sent back. Each task gets one round of corrections."""
        await self.phase("reviewing")
        work = "\n\n".join(f"Step {s.key} by {s.agent}: {s.title}\n" + external(f"step {s.key}", (s.output or {}).get("report", "")[:8000])
                           + "\nEvidence:\n" + external("evidence", "\n".join(f"[{c['n']}] {c.get('title', '')}: {c.get('quote', '')[:250]}" for c in (s.output or {}).get("sources", [])[:25]))
                           if s.status == "succeeded" else f"Step {s.key}: {s.title}\n{s.status}: {s.error}" for s in steps)
        r = cast(Review, await structured(self.agents["quality"], f"Objective:\n{self.task.objective}\n\nResults:\n{work}", self.tool_context("review"), self.event))
        by_key = {s.key: s for s in steps if s.status == "succeeded" and s.type == "agent"}
        fixes: dict[str, list[str]] = {}
        for i in r.issues:
            if not r.approved and i.step in by_key:
                fixes.setdefault(i.step, []).append(i.problem)
        await self.save(state={**self.task.state, "reviewed": True, "review": {"approved": r.approved, "issues": [i.model_dump() for i in r.issues], "notes": r.notes}})
        await self.event("review", {"approved": r.approved, "issues": len(r.issues), "redo": list(fixes)})
        for key, problems in fixes.items():
            s = by_key[key]
            await self.save_step(s, status="pending", spec={**s.spec, "feedback": problems, "previous": (s.output or {}).get("report", "")})
        return bool(fixes)

    async def write(self, steps: list[TaskStep]) -> tuple[str, list[dict[str, Any]]]:
        await self.phase("writing")
        good = [s for s in steps if s.status == "succeeded"]
        failed = [s for s in steps if s.status in ("failed", "skipped")]
        review = self.task.state.get("review") or {}
        prompt = [f"Objective:\n{self.task.objective}", f"The result must contain: {self.task.state.get('brief', '')}"]
        prompt += [f"Result of {s.agent}, step '{s.title}':\n" + external(f"step {s.key}", (s.output or {}).get("report", "")[:16_000]) for s in good]
        if failed:
            prompt.append("These steps did not finish. Tell the user what is missing because of it:\n" + "\n".join(f"- {s.title}: {s.error}" for s in failed))
        if review.get("notes") or review.get("issues"):
            prompt.append("Reviewer notes. Reflect them where they still apply:\n" + "\n".join(f"- {n}" for n in [*review.get("notes", []), *(i["problem"] for i in review.get("issues", []))]))
        charts = [a["name"] for s in good for a in (s.output or {}).get("artifacts", [])]
        if charts:
            prompt.append(f"These files are shown to the user below your answer: {', '.join(charts)}. Refer to them by name.")
        system = ("You are the orchestrator of HYB AI and you write the final answer for the user from your team's results. Answer the objective "
                  "directly, in Markdown, in the language of the objective. Keep the source numbers of the claims you use, like [3]. Add no facts "
                  f"that are not in the results. Do not describe the internal process.\n\n{RULES}")
        agent = self.agents["orchestrator"]
        ctx = router.CallContext(self.task.owner_id, "write", self.task.id, None, agent.model_id, self.budget)
        done = await router.chat(ctx, [Msg("user", "\n\n".join(prompt))], system=system)
        text, used, bad = verify(done.text, self.book)
        if bad:
            await self.event("citations_removed", {"numbers": bad})
        return text, used

    async def execute(self) -> tuple[str, list[dict[str, Any]]]:
        async with session() as db:
            row = (await db.execute(select(func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0),
                                           func.coalesce(func.sum(UsageRecord.cost_estimate), 0)).where(UsageRecord.task_id == self.task.id))).one()
        self.budget.tokens, self.budget.cost = int(row[0]), float(row[1])
        if self.task.kind == "agent" and not await self.steps():
            await self.plan()
        await self.phase("running")
        await self.run_steps()
        steps = await self.steps()
        failed = [s for s in steps if s.status == "failed"]
        if self.task.kind == "workflow":
            if failed:
                raise AppError(f"The step '{failed[0].title}' failed: {failed[0].error}", code="step_failed")
            ends = [s for s in steps if s.type == "output" and s.status == "succeeded"] or [s for s in steps if s.status == "succeeded"][-1:]
            text, used, _ = verify("\n\n".join((s.output or {}).get("report", "") for s in ends), self.book)
            return text, used
        if not any(s.status == "succeeded" for s in steps):
            raise AppError(f"No step finished. First problem: {failed[0].error if failed else 'unknown'}", code="step_failed")
        if self.agents["quality"].enabled and self.task.options.get("review", True) and not self.task.state.get("reviewed"):
            if await self.review(steps):
                await self.phase("running")
                await self.run_steps()
                steps = await self.steps()
        await self.check()
        return await self.write(steps)


async def run_task(task_id: uuid.UUID) -> None:
    async with session() as db:
        task = await db.get(Task, task_id)
        if task is None or task.status in ("succeeded", "failed", "cancelled"):
            return
        user = await db.get(User, task.owner_id)
        waiting = [uuid.UUID(f) for f in task.file_ids]
        task.status, task.started_at = "running", task.started_at or datetime.now(UTC)
        await db.commit()
    language = {"tr": "Turkish"}.get((user.preferences if user else {}).get("language", "en"), "English")
    run = Run(task, await load_agents(task.owner_id), language)
    status, values = "failed", {}
    try:
        await _wait_for_files(run, waiting)
        text, used = await run.execute()
        status, values = "succeeded", {"result": text, "citations": used, "phase": "done", "error": None}
    except Cancelled:
        status, values = "cancelled", {"error": None}
    except AppError as e:
        values = {"error": e.message}
    except asyncio.CancelledError:
        raise  # the worker is stopping; another worker continues from the saved steps
    except Exception as e:
        log.exception("task_crashed", task_id=str(task_id))
        values = {"error": f"Internal error ({type(e).__name__})."}
    if status != "succeeded":
        async with session() as db:
            await db.execute(update(TaskStep).where(TaskStep.task_id == task_id, TaskStep.status == "running").values(status="pending"))
            await db.commit()
    await run.save(status=status, finished_at=datetime.now(UTC), **values)
    await run.event("done", {"status": status, "message": values.get("error") or ""})


async def _wait_for_files(run: Run, ids: list[uuid.UUID]) -> None:
    """Files attached moments ago may still be processing."""
    announced = False
    while ids:
        async with session() as db:
            busy = await db.scalar(select(func.count()).select_from(File).where(File.id.in_(ids), File.status.in_(("queued", "processing"))))
        if not busy:
            return
        if not announced:
            await run.phase("waiting_for_files")
            announced = True
        await run.check()
        await asyncio.sleep(1)
