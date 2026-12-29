"""Metadata schema. Everything the UI shows is read from these tables."""

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 256


def new_id() -> str:
    return uuid.uuid4().hex[:16]


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB, datetime: DateTime(timezone=True)}


class Connection(Base):
    __tablename__ = "connections"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer, default=5432)
    dbname: Mapped[str] = mapped_column(String(120))
    username: Mapped[str] = mapped_column(String(120))
    password_enc: Mapped[str | None] = mapped_column(Text)
    sslmode: Mapped[str] = mapped_column(String(20), default="prefer")
    is_demo: Mapped[bool] = mapped_column(default=False)
    snapshot_status: Mapped[str] = mapped_column(String(20), default="none")  # none | running | ready | failed
    snapshot_error: Mapped[str | None] = mapped_column(Text)
    snapshot_at: Mapped[datetime | None]
    snapshot_bytes: Mapped[int | None] = mapped_column(BigInteger)
    schema_fingerprint: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Investigation(Base):
    __tablename__ = "investigations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    connection_id: Mapped[str] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"))
    root_id: Mapped[str] = mapped_column(String(32), index=True)  # first version of this query
    parent_id: Mapped[str | None] = mapped_column(String(32))
    version: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(200))
    sql: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(20), default="user")  # user | benchmark
    mode: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), index=True)
    stage: Mapped[str] = mapped_column(String(30), default="queued")
    task_id: Mapped[str | None] = mapped_column(String(64))
    config: Mapped[dict[str, Any]]
    baseline: Mapped[dict[str, Any] | None]
    plan: Mapped[dict[str, Any] | None]
    findings: Mapped[list[Any] | None]
    recommendation: Mapped[dict[str, Any] | None]
    usage: Mapped[dict[str, Any] | None]
    error: Mapped[dict[str, Any] | None]
    decision: Mapped[str | None] = mapped_column(String(20))  # adopted | dismissed, set by a person
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class Candidate(Base):
    __tablename__ = "candidates"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    investigation_id: Mapped[str] = mapped_column(ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    ordinal: Mapped[int]
    round: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(200))
    strategy: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(20))
    origin: Mapped[str] = mapped_column(String(20))
    sql: Mapped[str] = mapped_column(Text)
    ddl: Mapped[list[Any]]
    hypothesis: Mapped[str] = mapped_column(Text)
    expected_benefit: Mapped[str] = mapped_column(Text, default="")
    risks: Mapped[list[Any]]
    dependencies: Mapped[list[Any]]
    status: Mapped[str] = mapped_column(String(20), default="proposed", index=True)
    rejection: Mapped[str | None] = mapped_column(String(40))
    reason: Mapped[str | None] = mapped_column(Text)
    speedup: Mapped[float | None]
    rank: Mapped[int | None]
    score: Mapped[float | None]
    plan: Mapped[dict[str, Any] | None]
    measurement: Mapped[dict[str, Any] | None]
    equivalence: Mapped[dict[str, Any] | None]
    writes: Mapped[dict[str, Any] | None]
    storage: Mapped[dict[str, Any] | None]
    checks: Mapped[list[Any] | None]
    workload: Mapped[dict[str, Any] | None]  # filled by the impact simulator on request
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Event(Base):
    """Append-only trace. `stream` is an investigation, race, workload or benchmark id."""

    __tablename__ = "events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    stream: Mapped[str] = mapped_column(String(32))
    ts: Mapped[datetime] = mapped_column(server_default=func.now())
    agent: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict[str, Any] | None]
    __table_args__ = (Index("ix_events_stream_id", "stream", "id"),)


class Memory(Base):
    __tablename__ = "memories"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    investigation_id: Mapped[str] = mapped_column(ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    candidate_id: Mapped[str] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM))
    normalized_sql: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(32), index=True)
    schema_fingerprint: Mapped[str] = mapped_column(String(32))
    tables: Mapped[list[Any]]
    bottlenecks: Mapped[list[Any]]
    strategy: Mapped[str] = mapped_column(String(80), index=True)
    outcome: Mapped[str] = mapped_column(String(20))
    rejection: Mapped[str | None] = mapped_column(String(40))
    speedup: Mapped[float | None] = mapped_column(Float)
    lesson: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (Index("ix_memories_embedding", "embedding", postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"}),)


class Race(Base):
    __tablename__ = "races"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    investigation_id: Mapped[str] = mapped_column(ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    candidate_id: Mapped[str] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    laps: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict[str, Any] | None]
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class BenchmarkRun(Base):
    __tablename__ = "benchmark_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    task_id: Mapped[str | None] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(20))
    config: Mapped[dict[str, Any]]
    environment: Mapped[dict[str, Any] | None]
    summary: Mapped[dict[str, Any] | None]
    total: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class BenchmarkResult(Base):
    __tablename__ = "benchmark_results"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("benchmark_runs.id", ondelete="CASCADE"), index=True)
    query_key: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    trap: Mapped[str | None] = mapped_column(Text)
    investigation_id: Mapped[str | None] = mapped_column(ForeignKey("investigations.id", ondelete="SET NULL"))
    outcome: Mapped[str] = mapped_column(String(20))  # improved | unchanged | failed
    baseline_ms: Mapped[float | None]
    optimized_ms: Mapped[float | None]
    speedup: Mapped[float | None]
    strategy: Mapped[str | None] = mapped_column(String(80))
    naive: Mapped[dict[str, Any] | None]
    seconds: Mapped[float | None]


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict[str, Any] | None]
    secret_enc: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
