"""Authentication, CSRF, rate limits and small helpers shared by the routes."""
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db import get_db, session
from ..errors import Forbidden, NotFound, TooMany, Unauthorized
from ..models import AuditLog, AuthSession, RateWindow, User
from ..security import hash_token

COOKIE = "hyb_session"
CSRF_HEADER = "x-hyb-client"
DB = Annotated[AsyncSession, Depends(get_db)]


def client_ip(request: Request) -> str:
    if get_settings().trusted_proxy and (fwd := request.headers.get("x-forwarded-for")):
        # The last entry was added by our own proxy. Earlier entries can be made up by the client.
        return fwd.rsplit(",", 1)[-1].strip()
    return request.client.host if request.client else "unknown"


async def rate_limit(key: str, limit: int) -> None:
    window = int(time.time()) // 60
    async with session() as db:
        stmt = insert(RateWindow).values(key=key[:200], window=window, count=1)
        count = await db.scalar(stmt.on_conflict_do_update(index_elements=["key", "window"], set_={"count": RateWindow.count + 1}).returning(RateWindow.count))
        await db.commit()
    if count and count > limit:
        raise TooMany("Too many requests. Wait a minute and try again.")


async def current_user(request: Request, db: DB) -> User:
    header = request.headers.get("authorization", "")
    bearer = header[7:] if header.lower().startswith("bearer ") else None
    token = bearer or request.cookies.get(COOKIE)
    if not token:
        raise Unauthorized("Sign in to continue.")
    row = (await db.execute(select(AuthSession, User).join(User, User.id == AuthSession.user_id).where(AuthSession.token_hash == hash_token(token)))).first()
    now = datetime.now(UTC)
    if row is None or row[0].expires_at < now or not row[1].is_active:
        raise Unauthorized("Your session has ended. Sign in again.")
    sess, user = row
    if now - sess.last_seen_at > timedelta(minutes=5):
        sess.last_seen_at = now
    request.state.session_id = sess.id
    # Gives the connection back before the rate limiter takes one. Holding one while waiting for another
    # locks the server up once every connection is held by a request that waits.
    await db.commit()
    await rate_limit(f"user:{user.id}", get_settings().rate_limit_per_minute)
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def admin_user(user: CurrentUser) -> User:
    if user.role != "admin":
        raise Forbidden("Only an administrator can do this.")
    return user


Admin = Annotated[User, Depends(admin_user)]


async def owned(db: AsyncSession, model: Any, id_: uuid.UUID, user: User) -> Any:
    """Load a row that belongs to the user. Other people's rows look like missing ones."""
    row = await db.scalar(select(model).where(model.id == id_, model.owner_id == user.id))
    if row is None:
        raise NotFound("This item does not exist.")
    return row


def audit(db: AsyncSession, actor: uuid.UUID | None, action: str, target: Any = "", **detail: Any) -> None:
    db.add(AuditLog(actor_id=actor, action=action, target=str(target), detail=detail))
