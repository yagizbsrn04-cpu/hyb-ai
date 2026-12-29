"""Database schema. Every user-owned row carries owner_id and is deleted with its owner."""
import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

UUID = uuid.UUID


class Base(DeclarativeBase):
    type_annotation_map = {
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
        datetime: DateTime(timezone=True),
        str: Text,
    }


class IdMixin:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Stamped(IdMixin):
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


def owner_fk(**kw: Any) -> Any:
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, **kw)


class User(Stamped, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str]
    role: Mapped[str] = mapped_column(String(16), default="user")
    is_active: Mapped[bool] = mapped_column(default=True)
    # language, theme, default_models, memory switches, retention
    preferences: Mapped[dict[str, Any]] = mapped_column(default=dict)
    __table_args__ = (CheckConstraint("role in ('admin','user')", name="ck_users_role"),)


class AuthSession(IdMixin, Base):
    __tablename__ = "sessions"
    user_id: Mapped[UUID] = owner_fk()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    user_agent: Mapped[str] = mapped_column(String(300), default="")


class Provider(Stamped, Base):
    """A model or search service. The credential is encrypted and never returned by the API."""
    __tablename__ = "providers"
    owner_id: Mapped[UUID] = owner_fk()
    kind: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str] = mapped_column(default="")
    credential_enc: Mapped[str | None]
    credential_hint: Mapped[str] = mapped_column(String(16), default="")
    enabled: Mapped[bool] = mapped_column(default=True)
    last_check: Mapped[dict[str, Any] | None]


class ModelConfig(Stamped, Base):
    __tablename__ = "model_configs"
    owner_id: Mapped[UUID] = owner_fk()
    provider_id: Mapped[UUID] = mapped_column(ForeignKey("providers.id", ondelete="CASCADE"), index=True)
    model: Mapped[str] = mapped_column(String(200))
    label: Mapped[str] = mapped_column(String(200), default="")
    capabilities: Mapped[list[Any]] = mapped_column(default=list)
    context_window: Mapped[int] = mapped_column(default=32_000)
    max_output_tokens: Mapped[int] = mapped_column(default=4096)
    temperature: Mapped[float | None]
    timeout_s: Mapped[int] = mapped_column(default=120)
    max_retries: Mapped[int] = mapped_column(default=2)
    price_in: Mapped[float | None]  # per million tokens, entered by the user
    price_out: Mapped[float | None]
    priority: Mapped[int] = mapped_column(default=100)  # lower is tried first
    enabled: Mapped[bool] = mapped_column(default=True)
    extra: Mapped[dict[str, Any]] = mapped_column(default=dict)
    __table_args__ = (UniqueConstraint("provider_id", "model", name="uq_model_provider"),)


class Collection(Stamped, Base):
    __tablename__ = "collections"
    owner_id: Mapped[UUID] = owner_fk()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(default="")
    # When false, agents and chat cannot retrieve from this collection.
    agent_access: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (UniqueConstraint("owner_id", "name", name="uq_collection_name"),)


class File(Stamped, Base):
    __tablename__ = "files"
    owner_id: Mapped[UUID] = owner_fk()
    collection_id: Mapped[UUID | None] = mapped_column(ForeignKey("collections.id", ondelete="SET NULL"), index=True)
    task_id: Mapped[UUID | None] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16))  # document image audio video data archive
    format: Mapped[str] = mapped_column(String(16))
    mime: Mapped[str] = mapped_column(String(120))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)  # queued processing ready failed
    progress: Mapped[str] = mapped_column(default="")
    error: Mapped[str | None]
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)
    embedding_model: Mapped[str | None]


class Segment(Base):
    """Extracted content in reading or time order: a page, sheet, slide, transcript span or video frame."""
    __tablename__ = "segments"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    file_id: Mapped[UUID] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"))
    position: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))  # text table ocr transcript frame
    text: Mapped[str]
    page: Mapped[int | None]
    label: Mapped[str] = mapped_column(default="")
    start_ms: Mapped[int | None]
    end_ms: Mapped[int | None]
    speaker: Mapped[str | None]
    __table_args__ = (Index("ix_segments_file_pos", "file_id", "position"),)


class Chunk(Base):
    __tablename__ = "chunks"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    owner_id: Mapped[UUID] = owner_fk()
    file_id: Mapped[UUID] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]
    text: Mapped[str]
    page: Mapped[int | None]
    label: Mapped[str] = mapped_column(default="")
    start_ms: Mapped[int | None]
    # Dimension is left open because each embedding model has its own.
    embedding: Mapped[Any | None] = mapped_column(Vector())
    embedding_model: Mapped[str | None]
    tsv: Mapped[Any] = mapped_column(TSVECTOR, Computed("to_tsvector('simple', text)", persisted=True))
    __table_args__ = (Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),)


class Conversation(Stamped, Base):
    __tablename__ = "conversations"
    owner_id: Mapped[UUID] = owner_fk()
    title: Mapped[str] = mapped_column(String(200), default="")
    folder: Mapped[str] = mapped_column(String(80), default="")
    pinned: Mapped[bool] = mapped_column(default=False)
    collection_ids: Mapped[list[Any]] = mapped_column(default=list)


class Message(IdMixin, Base):
    __tablename__ = "messages"
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    seq: Mapped[int]
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str]
    status: Mapped[str] = mapped_column(String(16), default="complete")  # complete stopped failed
    error: Mapped[str | None]
    file_ids: Mapped[list[Any]] = mapped_column(default=list)
    citations: Mapped[list[Any]] = mapped_column(default=list)
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)
    __table_args__ = (UniqueConstraint("conversation_id", "seq", name="uq_message_seq"),)


class AgentConfig(Stamped, Base):
    """A user's override of a built-in agent, or a custom agent based on one."""
    __tablename__ = "agent_configs"
    owner_id: Mapped[UUID] = owner_fk()
    key: Mapped[str] = mapped_column(String(64))
    base: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(120), default="")
    description: Mapped[str] = mapped_column(default="")
    instructions: Mapped[str] = mapped_column(default="")
    tools: Mapped[list[Any] | None]  # null keeps the base agent's tools; can only narrow
    model_id: Mapped[UUID | None] = mapped_column(ForeignKey("model_configs.id", ondelete="SET NULL"))
    enabled: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (UniqueConstraint("owner_id", "key", name="uq_agent_key"),)


class Workflow(Stamped, Base):
    __tablename__ = "workflows"
    owner_id: Mapped[UUID] = owner_fk()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(default="")
    graph: Mapped[dict[str, Any]]


class Task(Stamped, Base):
    """One autonomous run: either planned by the orchestrator or defined by a workflow."""
    __tablename__ = "tasks"
    owner_id: Mapped[UUID] = owner_fk()
    kind: Mapped[str] = mapped_column(String(16))  # agent workflow
    workflow_id: Mapped[UUID | None] = mapped_column(ForeignKey("workflows.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    objective: Mapped[str]
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    phase: Mapped[str] = mapped_column(String(24), default="queued")
    options: Mapped[dict[str, Any]] = mapped_column(default=dict)
    limits: Mapped[dict[str, Any]] = mapped_column(default=dict)
    file_ids: Mapped[list[Any]] = mapped_column(default=list)
    state: Mapped[dict[str, Any]] = mapped_column(default=dict)
    result: Mapped[str | None]
    citations: Mapped[list[Any]] = mapped_column(default=list)
    error: Mapped[str | None]
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class TaskStep(IdMixin, Base):
    __tablename__ = "task_steps"
    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(64))
    position: Mapped[int]
    type: Mapped[str] = mapped_column(String(16))  # agent tool condition output
    agent: Mapped[str | None] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(300))
    spec: Mapped[dict[str, Any]] = mapped_column(default=dict)
    depends_on: Mapped[list[Any]] = mapped_column(default=list)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(default=0)
    output: Mapped[dict[str, Any] | None]
    error: Mapped[str | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("task_id", "key", name="uq_step_key"),)


class TaskEvent(Base):
    __tablename__ = "task_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"))
    step_key: Mapped[str | None] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(32))
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (Index("ix_task_events_task", "task_id", "id"),)


class Memory(Stamped, Base):
    """Long-term memory. Only the user creates, edits or approves entries."""
    __tablename__ = "memories"
    owner_id: Mapped[UUID] = owner_fk()
    content: Mapped[str]
    source: Mapped[str] = mapped_column(String(32), default="user")
    expires_at: Mapped[datetime | None]
    last_used_at: Mapped[datetime | None]
    tsv: Mapped[Any] = mapped_column(TSVECTOR, Computed("to_tsvector('simple', content)", persisted=True))
    __table_args__ = (Index("ix_memories_tsv", "tsv", postgresql_using="gin"),)


class UsageRecord(Base):
    """One row per model call attempt, including failures. Holds no prompt or response content."""
    __tablename__ = "usage_records"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    owner_id: Mapped[UUID] = owner_fk()
    task_id: Mapped[UUID | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"), index=True)
    step_key: Mapped[str | None] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(120))
    model: Mapped[str] = mapped_column(String(200))
    purpose: Mapped[str] = mapped_column(String(32))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated: Mapped[bool] = mapped_column(default=False)  # token counts guessed because none were reported
    cost_estimate: Mapped[float | None] = mapped_column(Float)
    latency_ms: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="ok")
    error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class Job(Stamped, Base):
    """Durable queue. A worker holds a lease; an expired lease makes the job claimable again."""
    __tablename__ = "jobs"
    owner_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(default=0)
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[datetime | None]
    claimed_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    error: Mapped[str | None]
    __table_args__ = (
        Index("ix_jobs_claim", "status", "run_after"),
        # At most one live job per subject, which makes enqueueing idempotent.
        Index("uq_jobs_live", "type", "subject_id", unique=True, postgresql_where="status in ('queued','running')"),
    )


class RateWindow(Base):
    __tablename__ = "rate_windows"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    window: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    count: Mapped[int] = mapped_column(default=0)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(default="")
    detail: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict[str, Any]]
