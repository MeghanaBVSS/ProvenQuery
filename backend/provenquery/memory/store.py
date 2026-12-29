"""Recall and storage of past experiments in pgvector."""

from collections import defaultdict
from typing import Any

from sqlalchemy import select

from provenquery.db.models import Memory
from provenquery.db.session import session

MIN_SIMILARITY = 0.6


def recall(vector: list[float], limit: int = 12, exclude: str | None = None, min_similarity: float = MIN_SIMILARITY) -> list[dict[str, Any]]:
    distance = Memory.embedding.cosine_distance(vector)
    stmt = select(Memory, distance.label("d")).order_by(distance).limit(limit)
    if exclude:
        stmt = stmt.where(Memory.investigation_id != exclude)
    with session() as s:
        return [{**as_dict(m), "similarity": round(1 - d, 3)} for m, d in s.execute(stmt).all() if 1 - d >= min_similarity]


def as_dict(m: Memory) -> dict[str, Any]:
    return {k: getattr(m, k) for k in ("id", "investigation_id", "candidate_id", "normalized_sql", "tables", "bottlenecks", "strategy", "outcome", "rejection", "speedup", "lesson")} | {"created_at": m.created_at.isoformat()}


def strategy_scores(matches: list[dict[str, Any]]) -> dict[str, float]:
    """A nudge between -0.12 and +0.12 per strategy. It changes the order of testing and nothing else: every
    candidate still has to pass a fresh experiment and a fresh audit."""
    acc: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for m in matches:
        acc[m["strategy"]].append((m["similarity"], 1.0 if m["outcome"] == "accepted" else -1.0))
    out: dict[str, float] = {}
    for strategy, votes in acc.items():
        weight = sum(w for w, _ in votes)
        score = 0.12 * sum(w * v for w, v in votes) / (weight + 1)
        if "+" not in strategy:
            out[strategy] = round(score, 4)
    return out
