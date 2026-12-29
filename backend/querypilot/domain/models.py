"""Typed domain models shared by every layer. All of them are JSON-serialisable, so they can cross
LangGraph checkpoints, Celery and the API unchanged."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Mode(StrEnum):
    deterministic = "deterministic"
    ai = "ai"


class Status(StrEnum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelling = "cancelling"
    cancelled = "cancelled"


class CandidateKind(StrEnum):
    index = "index"  # type: ignore[assignment]
    rewrite = "rewrite"
    combined = "combined"


class CandidateStatus(StrEnum):
    proposed = "proposed"
    accepted = "accepted"
    rejected = "rejected"


class Rejection(StrEnum):
    unsafe_sql = "unsafe_sql"
    execution_error = "execution_error"
    timeout = "timeout"
    incorrect_results = "incorrect_results"
    probe_counterexample = "probe_counterexample"
    ordering_changed = "ordering_changed"
    unverifiable = "unverifiable"
    schema_mismatch = "schema_mismatch"
    slower = "slower"
    no_improvement = "no_improvement"
    write_regression = "write_regression"
    storage_overhead = "storage_overhead"


class Thresholds(Model):
    """Limits the safety policy enforces. They are plain numbers compared in code, never in a prompt."""

    min_speedup: float = Field(1.15, ge=1.0, le=100, description="The 95% interval of the median speedup must stay above this")
    min_saving_ms: float = Field(0.05, ge=0, le=100_000, description="Lowest accepted time saved per run. A large ratio of almost nothing is still almost nothing")
    max_write_regression_pct: float = Field(100.0, ge=0, le=1000, description="Highest accepted write slowdown on any statement type")
    max_storage_overhead_pct: float = Field(60.0, ge=0, le=1000, description="Index size limit as a share of its table")
    max_storage_mb: float = Field(1024.0, ge=0, le=100_000)


class Budget(Model):
    max_candidates: int = Field(6, ge=1, le=12, description="Candidates tested per round")
    max_rounds: int = Field(2, ge=1, le=3)
    warmup_runs: int = Field(2, ge=0, le=5)
    min_runs: int = Field(7, ge=5, le=50)
    max_runs: int = Field(25, ge=5, le=100)
    measure_seconds: float = Field(6.0, ge=1, le=120, description="Target measuring time per candidate")
    statement_timeout_s: float = Field(30.0, ge=1, le=300)


class RunConfig(Model):
    thresholds: Thresholds = Field(default_factory=lambda: Thresholds())
    budget: Budget = Field(default_factory=lambda: Budget())


class PlanNode(Model):
    id: str
    type: str
    relation: str | None = None
    alias: str | None = None
    index: str | None = None
    join_type: str | None = None
    condition: str | None = None
    filter: str | None = None
    sort_key: list[str] = []
    startup_cost: float = 0
    total_cost: float = 0
    est_rows: float = 0
    actual_rows: float = 0  # total over all loops
    loops: float = 1
    rows_removed: float = 0
    total_ms: float = 0  # wall time including children, normalised for loops and workers
    self_ms: float = 0
    self_pct: float = 0
    hit_blocks: int = 0  # exclusive of children
    read_blocks: int = 0
    temp_blocks: int = 0
    est_error: float = 1  # max(actual/estimate, estimate/actual)
    workers: int = 0
    never_executed: bool = False
    detail: dict[str, Any] = {}
    flags: list[str] = []
    children: list["PlanNode"] = []


class Plan(Model):
    root: PlanNode
    execution_ms: float
    planning_ms: float
    jit_ms: float = 0
    hit_blocks: int = 0
    read_blocks: int = 0
    temp_blocks: int = 0
    bottleneck_id: str | None = None
    shape_hash: str = ""


class Finding(Model):
    code: str
    severity: Literal["high", "medium", "low"]
    title: str
    detail: str
    node_id: str | None = None
    relation: str | None = None
    evidence: dict[str, Any] = {}


class Proposal(Model):
    """What a strategist hands over. Nothing in it is trusted until the experiment and the audit are done."""

    title: str = Field(max_length=160)
    strategy: str = Field(max_length=60)
    kind: CandidateKind
    sql: str | None = None
    ddl: list[str] = []
    hypothesis: str = Field(max_length=900)
    expected_benefit: str = Field("", max_length=600)
    risks: list[str] = []
    dependencies: list[str] = []
    origin: Literal["rules", "llm", "memory"] = "rules"
    priority: float = 0


class Series(Model):
    runs_ms: list[float]
    median_ms: float
    p95_ms: float | None = None
    mean_ms: float
    min_ms: float
    max_ms: float
    stdev_ms: float
    planning_median_ms: float
    hit_blocks: int
    read_blocks: int
    temp_blocks: int
    rows: int


class Measurement(Model):
    baseline: Series
    candidate: Series
    speedup: float
    ci_low: float
    ci_high: float
    p_value: float
    warmups: int
    order: str = "interleaved ABBA"
    notes: list[str] = []


class ProbeResult(Model):
    name: str
    description: str
    applied: list[str] = []
    passed: bool
    orig_rows: int | None = None
    cand_rows: int | None = None
    missing: int = 0
    extra: int = 0
    error: str | None = None


class Equivalence(Model):
    verdict: Literal["equivalent", "different", "unverifiable"]
    method: str
    orig_rows: int | None = None
    cand_rows: int | None = None
    missing_rows: int = 0  # in the original but not in the candidate
    extra_rows: int = 0
    missing_sample: list[list[Any]] = []
    extra_sample: list[list[Any]] = []
    columns: list[str] = []
    ordering: Literal["not_required", "identical", "ties_only", "different", "unverifiable"] = "not_required"
    probes: list[ProbeResult] = []
    reason: str = ""


class WriteOp(Model):
    table: str
    op: Literal["insert", "update", "delete"]
    rows: int
    baseline_ms: float
    candidate_ms: float
    regression_pct: float
    baseline_wal_bytes: int
    candidate_wal_bytes: int


class WriteImpact(Model):
    ops: list[WriteOp]
    worst_regression_pct: float
    runs: int


class Storage(Model):
    index_bytes: int = 0
    table_bytes: int = 0
    overhead_pct: float = 0
    build_ms: float = 0
    indexes: list[dict[str, Any]] = []


class Audit(Model):
    accepted: bool
    rejection: Rejection | None = None
    reason: str
    checks: list[dict[str, Any]]


PlanNode.model_rebuild()
