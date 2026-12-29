"""Accounts, sessions, preferences and account deletion."""
import hmac
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, EmailStr, Field, SecretStr
from sqlalchemy import delete, func, select, text

from .. import __version__, isolate, storage
from ..config import get_settings
from ..errors import AppError, Conflict, Forbidden, Unauthorized
from ..models import AuditLog, AuthSession, SystemSetting, User
from ..security import hash_password, new_token, verify_password
from .deps import COOKIE, DB, Admin, CurrentUser, audit, client_ip, rate_limit

router = APIRouter(tags=["accounts"])


class Credentials(BaseModel):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=200)


class Registration(BaseModel):
    email: EmailStr
    password: SecretStr = Field(min_length=10, max_length=200)
    name: str = Field("", max_length=120)
    language: Literal["en", "tr"] = "en"
    setup_token: SecretStr | None = None


def public_user(u: User) -> dict[str, Any]:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "preferences": u.preferences, "created_at": u.created_at}


async def registration_open(db: Any) -> bool:
    row = await db.get(SystemSetting, "registration")
    return bool(row and row.value.get("open"))


async def _start_session(db: Any, user: User, request: Request, response: Response) -> str:
    s = get_settings()
    token, digest = new_token()
    db.add(AuthSession(user_id=user.id, token_hash=digest, expires_at=datetime.now(UTC) + timedelta(days=s.session_days),
                       user_agent=request.headers.get("user-agent", "")[:300]))
    response.set_cookie(COOKIE, token, max_age=s.session_days * 86400, httponly=True, secure=s.cookie_secure, samesite="lax", path="/")
    return token


@router.get("/status")
async def status(db: DB) -> dict[str, Any]:
    """Public facts the sign-in page and the desktop setup need."""
    first = (await db.scalar(select(func.count()).select_from(User))) == 0
    return {"app": "hyb-ai", "version": __version__, "needs_setup": first, "registration_open": first or await registration_open(db),
            "setup_token_required": first and get_settings().setup_token is not None}


@router.post("/auth/register", status_code=201)
async def register(body: Registration, request: Request, response: Response, db: DB) -> dict[str, Any]:
    s = get_settings()
    await rate_limit(f"auth:{client_ip(request)}", s.auth_rate_limit_per_minute)
    # Two simultaneous first registrations must not both become administrator.
    await db.execute(text("select pg_advisory_xact_lock(724501)"))
    first = (await db.scalar(select(func.count()).select_from(User))) == 0
    if first and s.setup_token:
        given = body.setup_token.get_secret_value() if body.setup_token else ""
        if not hmac.compare_digest(given.encode(), s.setup_token.get_secret_value().encode()):
            raise Forbidden("The setup token is wrong. It is in the server's HYB_SETUP_TOKEN setting.", code="setup_token")
    if not first and not await registration_open(db):
        raise Forbidden("Registration is closed. Ask an administrator for an account.", code="registration_closed")
    email = body.email.lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        raise Conflict("An account with this email already exists.")
    user = User(id=uuid.uuid4(), email=email, name=body.name.strip(), password_hash=hash_password(body.password.get_secret_value()),
                role="admin" if first else "user", preferences={"language": body.language, "theme": "system", "memory": {"use": True, "tasks": False}})
    db.add(user)
    await db.flush()
    await _start_session(db, user, request, response)
    audit(db, user.id, "account.register", user.id)
    await db.commit()
    await db.refresh(user)
    return public_user(user)


@router.post("/auth/login")
async def login(body: Credentials, request: Request, response: Response, db: DB) -> dict[str, Any]:
    limit = get_settings().auth_rate_limit_per_minute
    email = body.email.lower()
    await rate_limit(f"auth:{client_ip(request)}", limit)
    await rate_limit(f"login:{email}", limit)
    user = await db.scalar(select(User).where(User.email == email))
    if not verify_password(user.password_hash if user else None, body.password.get_secret_value()) or user is None or not user.is_active:
        audit(db, None, "account.login_failed")
        await db.commit()
        raise Unauthorized("The email or password is wrong.", code="bad_credentials")
    await _start_session(db, user, request, response)
    audit(db, user.id, "account.login")
    await db.commit()
    return public_user(user)


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, response: Response, user: CurrentUser, db: DB) -> None:
    await db.execute(delete(AuthSession).where(AuthSession.id == request.state.session_id))
    await db.commit()
    response.delete_cookie(COOKIE, path="/")


@router.get("/me")
async def me(user: CurrentUser) -> dict[str, Any]:
    return public_user(user)


class MemoryPrefs(BaseModel):
    use: bool = True
    tasks: bool = False


class VideoPrefs(BaseModel):
    interval_s: float = Field(10, ge=1, le=600)
    max_frames: int = Field(48, ge=1, le=500)


class Preferences(BaseModel):
    language: Literal["en", "tr"] | None = None
    theme: Literal["system", "light", "dark"] | None = None
    default_models: dict[Literal["chat", "vision", "embeddings", "stt", "tts"], uuid.UUID | None] | None = None
    memory: MemoryPrefs | None = None
    video: VideoPrefs | None = None
    notify_tasks: bool | None = None


class Profile(BaseModel):
    name: str | None = Field(None, max_length=120)
    preferences: Preferences | None = None


@router.patch("/me")
async def update_me(body: Profile, user: CurrentUser, db: DB) -> dict[str, Any]:
    if body.name is not None:
        user.name = body.name.strip()
    if body.preferences:
        user.preferences = {**user.preferences, **body.preferences.model_dump(mode="json", exclude_none=True)}
    await db.commit()
    await db.refresh(user)
    return public_user(user)


class PasswordChange(BaseModel):
    current: SecretStr
    new: SecretStr = Field(min_length=10, max_length=200)


@router.post("/me/password", status_code=204)
async def change_password(body: PasswordChange, request: Request, user: CurrentUser, db: DB) -> None:
    await rate_limit(f"login:{user.email}", get_settings().auth_rate_limit_per_minute)
    if not verify_password(user.password_hash, body.current.get_secret_value()):
        raise Forbidden("The current password is wrong.", code="bad_credentials")
    user.password_hash = hash_password(body.new.get_secret_value())
    # Everyone else who is signed in as this user is signed out.
    await db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.id != request.state.session_id))
    audit(db, user.id, "account.password_changed")
    await db.commit()


@router.get("/me/sessions")
async def sessions(request: Request, user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    rows = (await db.scalars(select(AuthSession).where(AuthSession.user_id == user.id).order_by(AuthSession.last_seen_at.desc()))).all()
    return [{"id": r.id, "user_agent": r.user_agent, "last_seen_at": r.last_seen_at, "current": r.id == request.state.session_id} for r in rows]


@router.delete("/me/sessions/{session_id}", status_code=204)
async def end_session(session_id: uuid.UUID, user: CurrentUser, db: DB) -> None:
    await db.execute(delete(AuthSession).where(AuthSession.id == session_id, AuthSession.user_id == user.id))
    await db.commit()


class Confirm(BaseModel):
    password: SecretStr


@router.post("/me/delete", status_code=204)
async def delete_account(body: Confirm, response: Response, user: CurrentUser, db: DB) -> None:
    await rate_limit(f"login:{user.email}", get_settings().auth_rate_limit_per_minute)
    if not verify_password(user.password_hash, body.password.get_secret_value()):
        raise Forbidden("The password is wrong.", code="bad_credentials")
    if user.role == "admin":
        admins = await db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active))
        users = await db.scalar(select(func.count()).select_from(User))
        if admins == 1 and users and users > 1:
            raise Conflict("You are the only administrator. Make someone else an administrator first.")
    uid = user.id
    audit(db, None, "account.deleted")
    await db.execute(delete(User).where(User.id == uid))
    await db.commit()
    await storage.delete_owner(uid)
    response.delete_cookie(COOKIE, path="/")


# Administration

@router.get("/admin/users")
async def list_users(_: Admin, db: DB) -> list[dict[str, Any]]:
    rows = (await db.scalars(select(User).order_by(User.created_at))).all()
    return [{"id": u.id, "email": u.email, "name": u.name, "role": u.role, "is_active": u.is_active, "created_at": u.created_at} for u in rows]


class UserPatch(BaseModel):
    role: Literal["admin", "user"] | None = None
    is_active: bool | None = None


@router.patch("/admin/users/{user_id}", status_code=204)
async def patch_user(user_id: uuid.UUID, body: UserPatch, admin: Admin, db: DB) -> None:
    if user_id == admin.id:
        raise AppError("You cannot change your own role or access.")
    target = await db.get(User, user_id)
    if target is None:
        raise AppError("This user does not exist.", status=404, code="not_found")
    if body.role:
        target.role = body.role
    if body.is_active is not None:
        target.is_active = body.is_active
        if not body.is_active:
            await db.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
    audit(db, admin.id, "admin.user_changed", user_id, **body.model_dump(exclude_none=True))
    await db.commit()


class SystemPatch(BaseModel):
    registration_open: bool


@router.get("/admin/system")
async def system(_: Admin, db: DB) -> dict[str, Any]:
    import shutil

    from ..processing.media import builtin_stt_available
    s = get_settings()
    return {"registration_open": await registration_open(db), "version": __version__,
            "checks": {"sandbox": isolate.strict_available(), "code_execution": isolate.code_execution_enabled(),
                       "ffmpeg": shutil.which("ffmpeg") is not None, "ocr": shutil.which("tesseract") is not None,
                       "builtin_speech_recognition": builtin_stt_available(), "builtin_speech": shutil.which("espeak-ng") is not None},
            "limits": {k: getattr(s, k) for k in ("max_upload_mb", "max_document_mb", "max_audio_minutes", "max_video_minutes", "max_task_steps", "max_agent_iterations",
                                                  "max_parallel_steps", "max_task_seconds", "max_task_tokens", "max_task_cost", "max_active_tasks_per_user", "user_storage_mb")}}


@router.patch("/admin/system", status_code=204)
async def patch_system(body: SystemPatch, admin: Admin, db: DB) -> None:
    await db.merge(SystemSetting(key="registration", value={"open": body.registration_open}))
    audit(db, admin.id, "admin.registration", detail_open=body.registration_open)
    await db.commit()


@router.get("/admin/audit")
async def audit_log(_: Admin, db: DB, before: int | None = None) -> list[dict[str, Any]]:
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(100)
    if before:
        q = q.where(AuditLog.id < before)
    return [{"id": a.id, "actor_id": a.actor_id, "action": a.action, "target": a.target, "detail": a.detail, "created_at": a.created_at} for a in (await db.scalars(q)).all()]
