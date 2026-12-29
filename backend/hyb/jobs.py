"""Durable job queue on PostgreSQL. See docs/architecture.md for why there is no separate broker."""
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .db import session
from .models import Job


async def enqueue(db: AsyncSession, type_: str, subject_id: uuid.UUID, owner_id: uuid.UUID | None) -> None:
    """Joins the caller's transaction. A second live job for the same subject is ignored."""
    await db.execute(insert(Job).values(id=uuid.uuid4(), type=type_, subject_id=subject_id, owner_id=owner_id)
                     .on_conflict_do_nothing(index_elements=["type", "subject_id"], index_where=text("status in ('queued','running')")))


async def claim(worker: str) -> Job | None:
    now = datetime.now(UTC)
    s = get_settings()
    async with session() as db:
        job = await db.scalar(
            select(Job).where(or_((Job.status == "queued") & (Job.run_after <= now),
                                  (Job.status == "running") & (Job.lease_until < now)))
            .order_by(Job.run_after).limit(1).with_for_update(skip_locked=True))
        if job is None:
            return None
        job.status, job.lease_owner = "running", worker
        job.lease_until, job.claimed_at = now + timedelta(seconds=s.job_lease_seconds), now
        job.attempts += 1
        await db.commit()
        return job


async def heartbeat(job_id: uuid.UUID, worker: str) -> bool:
    async with session() as db:
        r = await db.execute(update(Job).where(Job.id == job_id, Job.lease_owner == worker, Job.status == "running")
                             .values(lease_until=datetime.now(UTC) + timedelta(seconds=get_settings().job_lease_seconds)).returning(Job.id))
        await db.commit()
        return r.first() is not None


async def finish(job_id: uuid.UUID, worker: str, status: str, *, error: str | None = None, delay: float = 0,
                 refund: bool = False) -> None:
    """status 'queued' returns the job to the queue, for a retry or because the worker is stopping."""
    values: dict[str, Any] = {"status": status, "error": error, "lease_owner": None, "lease_until": None}
    if refund:  # an orderly shutdown is not a failed attempt
        values["attempts"] = Job.attempts - 1
    if status == "queued":
        values["run_after"] = datetime.now(UTC) + timedelta(seconds=delay)
    else:
        values["finished_at"] = datetime.now(UTC)
    async with session() as db:
        await db.execute(update(Job).where(Job.id == job_id, Job.lease_owner == worker).values(**values))
        await db.commit()


async def stats(db: AsyncSession, owner_id: uuid.UUID | None = None) -> dict[str, float | int | None]:
    q = select(func.count().filter(Job.status == "queued"), func.count().filter(Job.status == "running"),
               func.count().filter(Job.status == "failed"),
               func.avg(func.extract("epoch", Job.claimed_at - Job.created_at)).filter(Job.claimed_at.is_not(None)))
    if owner_id:
        q = q.where(Job.owner_id == owner_id)
    queued, running, failed, wait = (await db.execute(q)).one()
    return {"queued": queued, "running": running, "failed": failed, "avg_wait_s": round(float(wait), 2) if wait is not None else None}
