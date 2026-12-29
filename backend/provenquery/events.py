"""Live progress. Durable events go to PostgreSQL and wake subscribers through Redis. Ticks are Redis only."""

import json
from functools import lru_cache
from typing import Any

import redis
import structlog

from provenquery.config import env
from provenquery.db.models import Event
from provenquery.db.session import session

log = structlog.get_logger(__name__)


@lru_cache
def client() -> redis.Redis:
    return redis.Redis.from_url(env().redis_url, decode_responses=True, socket_timeout=5)


def as_dict(e: Event) -> dict[str, Any]:
    return {"id": e.id, "stream": e.stream, "ts": e.ts.isoformat(), "agent": e.agent, "kind": e.kind, "title": e.title, "detail": e.detail, "data": e.data}


def emit(stream: str, agent: str, kind: str, title: str, detail: str | None = None, **data: Any) -> None:
    with session() as s:
        e = Event(stream=stream, agent=agent, kind=kind, title=title, detail=detail, data=data or None)
        s.add(e)
        s.flush()
        s.refresh(e)
        payload = as_dict(e)
    log.info("event", stream=stream, agent=agent, kind=kind, title=title)
    _publish(stream, payload)


def tick(stream: str, **data: Any) -> None:
    """High-frequency progress that is not worth keeping."""
    _publish(stream, {"kind": "tick", "stream": stream, "data": data})


def _publish(stream: str, payload: dict[str, Any]) -> None:
    try:
        client().publish(f"pq:{stream}", json.dumps(payload))
    except redis.RedisError as e:  # subscribers fall back to polling the table
        log.warning("publish_failed", error=str(e))


def request_cancel(stream: str) -> None:
    client().set(f"pq:cancel:{stream}", "1", ex=86400)


def cancel_requested(stream: str) -> bool:
    try:
        return bool(client().exists(f"pq:cancel:{stream}"))
    except redis.RedisError:
        return False


def clear_cancel(stream: str) -> None:
    client().delete(f"pq:cancel:{stream}")
