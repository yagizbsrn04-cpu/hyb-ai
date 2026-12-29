"""Background worker. Run with: python -m hyb.worker"""
import asyncio
import os
import signal
import socket
import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import delete, select, update

from . import jobs, storage
from .agents.engine import run_task
from .config import get_settings
from .db import dispose, session
from .errors import AppError
from .models import AuditLog, AuthSession, File, Job, Memory, RateWindow, Task, TaskEvent
from .observability import configure
from .processing.pipeline import process_file

log = structlog.get_logger()
HANDLERS = {"process_file": process_file, "run_task": run_task}


class Worker:
    def __init__(self, concurrency: int | None = None):
        self.name = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.concurrency = concurrency or get_settings().worker_concurrency
        self.stopping = asyncio.Event()
        self.active: set[asyncio.Task[None]] = set()

    async def run(self) -> None:
        log.info("worker_started", worker=self.name, concurrency=self.concurrency)
        next_cleanup = 0.0
        loop = asyncio.get_running_loop()
        while not self.stopping.is_set():
            job = None
            try:
                if loop.time() >= next_cleanup:
                    next_cleanup = loop.time() + 3600
                    await cleanup()
                if len(self.active) < self.concurrency:
                    job = await jobs.claim(self.name)
            except Exception:
                log.exception("worker_loop_error")
                await self._pause(3)
                continue
            if job:
                t = asyncio.create_task(self._run_job(job))
                self.active.add(t)
                t.add_done_callback(self.active.discard)
            else:
                await self._pause(0.5)
        for t in list(self.active):
            t.cancel()
        await asyncio.gather(*self.active, return_exceptions=True)
        log.info("worker_stopped", worker=self.name)

    async def _pause(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self.stopping.wait(), seconds)
        except TimeoutError:
            pass

    async def _run_job(self, job: Job) -> None:
        structlog.contextvars.bind_contextvars(job_id=str(job.id), subject_id=str(job.subject_id))
        if job.attempts > get_settings().job_max_attempts:
            await _give_up(job, "The work was interrupted too many times.")
            await jobs.finish(job.id, self.name, "failed", error="too many attempts")
            return
        work = asyncio.create_task(HANDLERS[job.type](job.subject_id))
        lost = False
        try:
            while not work.done():
                await asyncio.wait({work}, timeout=get_settings().job_lease_seconds / 4)
                if not work.done() and not await self._beat(job):
                    # Another worker owns the job now. Stop, so that only one of them writes.
                    lost = True
                    work.cancel()
                    break
            await work
            await jobs.finish(job.id, self.name, "done")
            log.info("job_done", type=job.type)
        except asyncio.CancelledError:
            work.cancel()
            await asyncio.gather(work, return_exceptions=True)
            if not lost:
                await jobs.finish(job.id, self.name, "queued", error="worker stopped", refund=True)
        except Exception as e:
            log.exception("job_failed", type=job.type, attempt=job.attempts)
            message = e.message if isinstance(e, AppError) else f"Internal error ({type(e).__name__})."
            if job.attempts < get_settings().job_max_attempts:
                await jobs.finish(job.id, self.name, "queued", error=message, delay=5 * 2**job.attempts)
            else:
                await _give_up(job, message)
                await jobs.finish(job.id, self.name, "failed", error=message)

    async def _beat(self, job: Job) -> bool:
        try:
            return await jobs.heartbeat(job.id, self.name)
        except Exception:
            # The database may be away for a moment. The lease outlives several missed beats.
            log.warning("heartbeat_failed")
            return True


async def _give_up(job: Job, message: str) -> None:
    async with session() as db:
        now = datetime.now(UTC)
        if job.type == "process_file":
            await db.execute(update(File).where(File.id == job.subject_id).values(status="failed", error=message, progress=""))
        else:
            await db.execute(update(Task).where(Task.id == job.subject_id).values(status="failed", error=message, finished_at=now))
        await db.commit()


async def cleanup() -> None:
    """Apply the retention rules."""
    s, now = get_settings(), datetime.now(UTC)
    async with session() as db:
        await db.execute(delete(AuthSession).where(AuthSession.expires_at < now))
        await db.execute(delete(Memory).where(Memory.expires_at < now))
        await db.execute(delete(TaskEvent).where(TaskEvent.created_at < now - timedelta(days=s.retention_days_task_events)))
        await db.execute(delete(AuditLog).where(AuditLog.created_at < now - timedelta(days=s.retention_days_audit)))
        await db.execute(delete(Job).where(Job.finished_at < now - timedelta(days=14)))
        await db.execute(delete(RateWindow).where(RateWindow.window < int(now.timestamp()) // 60 - 60))
        await db.commit()
        # Directories without a row are left over from interrupted uploads or deletions.
        known = {str(i) for i in (await db.scalars(select(File.id))).all()}
    root = s.files_dir
    if root.is_dir():
        for owner in root.iterdir():
            for d in owner.iterdir():
                if d.name not in known and now.timestamp() - d.stat().st_mtime > 3600:
                    await storage.delete_file(uuid.UUID(owner.name), uuid.UUID(d.name))


async def main() -> None:
    configure()
    w = Worker()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, w.stopping.set)
    try:
        await w.run()
    finally:
        await dispose()


if __name__ == "__main__":
    asyncio.run(main())
