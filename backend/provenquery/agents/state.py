from typing import Any, TypedDict


class State(TypedDict, total=False):
    """Everything the workflow needs to resume. Only JSON-compatible values, so checkpoints stay portable."""

    investigation_id: str
    connection_id: str
    template: str
    sql: str
    mode: str
    config: dict[str, Any]
    findings: list[dict[str, Any]]
    plan: dict[str, Any]
    baseline: dict[str, Any]
    matches: list[dict[str, Any]]
    backlog: list[dict[str, Any]]  # proposals that were not selected yet
    pending: list[str]  # candidate ids still to be tested
    current: str | None
    tested: list[dict[str, Any]]  # {id, strategy, kind, status, rejection, reason, speedup, ddl, title}
    round: int
    usage: dict[str, Any]
    recommendation: dict[str, Any]
