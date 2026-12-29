"""Typed request and response models of the HTTP API."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from provenquery.domain.models import (
    Budget,
    Equivalence,
    Finding,
    Measurement,
    Mode,
    Plan,
    RunConfig,
    Series,
    Thresholds,
    WriteImpact,
)
from provenquery.settings_store import Settings


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ErrorBody(BaseModel):
    code: str
    message: str
    detail: dict[str, Any] = {}


class ErrorResponse(BaseModel):
    error: ErrorBody


class ConnectionIn(In):
    name: str = Field(min_length=1, max_length=120)
    host: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9_.:-]+$")
    port: int = Field(5432, ge=1, le=65535)
    dbname: str = Field(min_length=1, max_length=120)
    username: str = Field(min_length=1, max_length=120)
    password: str | None = Field(None, max_length=500)
    sslmode: Literal["disable", "prefer", "require", "verify-ca", "verify-full"] = "prefer"


class ConnectionOut(Out):
    id: str
    name: str
    host: str
    port: int
    dbname: str
    username: str
    sslmode: str
    is_demo: bool
    snapshot_status: str
    snapshot_error: str | None
    snapshot_at: datetime | None
    snapshot_bytes: int | None
    schema_fingerprint: str | None


class ConnectionTest(BaseModel):
    server_version: str
    bytes: int
    tables: int
    warnings: list[str]


class DatasetIn(In):
    size: Literal["small", "medium", "large"]


class QueryIn(In):
    connection_id: str = Field(max_length=32)
    sql: str = Field(min_length=1, max_length=50_000)


class PreviewOut(BaseModel):
    plan: Plan
    findings: list[Finding]
    executed: bool


class InvestigationIn(QueryIn):
    mode: Mode | None = None
    thresholds: Thresholds | None = None
    budget: Budget | None = None
    parent_id: str | None = Field(None, max_length=32)
    title: str | None = Field(None, max_length=200)


class InvestigationSummary(Out):
    id: str
    connection_id: str
    root_id: str
    parent_id: str | None
    version: int
    title: str
    sql: str
    source: str
    mode: str
    status: str
    stage: str
    error: dict[str, Any] | None
    decision: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    baseline_ms: float | None = None
    winner: str | None = None
    speedup: float | None = None
    candidates: int = 0
    rejected: int = 0


class CandidateOut(Out):
    id: str
    investigation_id: str
    ordinal: int
    round: int
    title: str
    strategy: str
    kind: str
    origin: str
    sql: str
    ddl: list[str]
    hypothesis: str
    expected_benefit: str
    risks: list[str]
    dependencies: list[str]
    status: str
    rejection: str | None
    reason: str | None
    speedup: float | None
    rank: int | None
    score: float | None
    plan: Plan | None
    measurement: Measurement | None
    equivalence: Equivalence | None
    writes: WriteImpact | None
    storage: dict[str, Any] | None
    checks: list[dict[str, Any]] | None
    workload: dict[str, Any] | None
    created_at: datetime


class InvestigationOut(InvestigationSummary):
    config: RunConfig
    baseline: Series | None
    plan: Plan | None
    findings: list[Finding] | None
    recommendation: dict[str, Any] | None
    usage: dict[str, Any] | None
    decision_note: str | None
    decided_at: datetime | None
    formatted_sql: str = ""  # same layout as the candidates' SQL, so that a diff shows only real changes
    items: list[CandidateOut] = []


class DecisionIn(In):
    decision: Literal["adopted", "dismissed"]
    note: str | None = Field(None, max_length=1000)


class EventOut(BaseModel):
    id: int
    stream: str
    ts: str
    agent: str
    kind: str
    title: str
    detail: str | None
    data: dict[str, Any] | None


class RaceIn(In):
    candidate_id: str | None = Field(None, max_length=32)


class RaceOut(Out):
    id: str
    investigation_id: str
    candidate_id: str
    status: str
    laps: int
    result: dict[str, Any] | None
    error: str | None
    created_at: datetime
    title: str | None = None


class GraveOut(CandidateOut):
    query_title: str
    original_sql: str


class Lineage(BaseModel):
    root_id: str
    title: str
    versions: list[InvestigationSummary]


class MemoryOut(BaseModel):
    id: str
    investigation_id: str
    candidate_id: str
    normalized_sql: str
    tables: list[str]
    bottlenecks: list[str]
    strategy: str
    outcome: str
    rejection: str | None
    speedup: float | None
    lesson: str
    created_at: str
    similarity: float | None = None


class StrategyStats(BaseModel):
    strategy: str
    tried: int
    accepted: int
    success_rate: float
    median_speedup: float | None
    top_rejection: str | None


class BenchmarkIn(In):
    keys: list[str] | None = Field(None, max_length=100)
    naive: bool = True
    measure_seconds: float = Field(2.5, ge=1, le=30)


class BenchmarkOut(Out):
    id: str
    status: str
    mode: str
    config: dict[str, Any]
    environment: dict[str, Any] | None
    summary: dict[str, Any] | None
    total: int
    done: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class BenchmarkResultOut(Out):
    query_key: str
    title: str
    category: str
    trap: str | None
    investigation_id: str | None
    outcome: str
    baseline_ms: float | None
    optimized_ms: float | None
    speedup: float | None
    strategy: str | None
    naive: dict[str, Any] | None
    seconds: float | None


class BenchmarkDetail(BenchmarkOut):
    results: list[BenchmarkResultOut] = []


class SampleOut(BaseModel):
    key: str
    title: str
    category: str
    sql: str
    trap: str | None


class SettingsOut(BaseModel):
    settings: Settings
    keys: dict[str, str | None]
    dataset_admin: bool


class KeyIn(In):
    provider: Literal["anthropic", "openai", "gemini"]
    key: str = Field(min_length=8, max_length=500)


class LatencyPoint(BaseModel):
    at: datetime
    title: str
    investigation_id: str
    baseline_ms: float
    optimized_ms: float


class Overview(BaseModel):
    analyzed: int
    improved: int
    median_speedup: float | None
    saved_ms_per_run: float
    prevented: int
    prevented_by_reason: dict[str, int]
    active: int
    candidates: int
    recent: list[InvestigationSummary]
    latency: list[LatencyPoint]
    bottlenecks: list[dict[str, Any]]


class Accepted(BaseModel):
    id: str
    status: str = "queued"
