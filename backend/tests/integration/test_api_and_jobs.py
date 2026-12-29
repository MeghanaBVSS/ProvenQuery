"""HTTP API and background jobs, with a real Celery worker in its own process."""

import json
import os
import signal
import subprocess
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient

from provenquery import settings_store
from provenquery.api.main import app
from provenquery.config import env
from provenquery.experiments import sandbox

from .conftest import start_worker, wait_for

FAST = {"measure_seconds": 1, "min_runs": 5, "max_runs": 9, "warmup_runs": 1}
QUERY = {"connection_id": "demo", "sql": "SELECT id, status FROM orders WHERE customer_id = 11"}
LOOSE = {"max_write_regression_pct": 1000, "max_storage_overhead_pct": 1000}


@pytest.fixture(scope="module")
def api() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def finished(api: TestClient, path: str) -> Any:
    def check() -> Any:
        d = api.get(path).json()
        return d if d["status"] in ("completed", "failed", "cancelled") else None

    return wait_for(check, 90, 0.2)


def test_health(api: TestClient) -> None:
    assert api.get("/health/live").json() == {"status": "ok"}
    assert api.get("/health/ready").json()["checks"] == {"database": "ok", "redis": "ok", "sandbox": "ok"}


@pytest.mark.parametrize("method,path,body,status,code", [
    ("post", "/investigations", QUERY | {"sql": "DROP TABLE orders"}, 422, "unsafe_sql"),
    ("post", "/investigations", QUERY | {"surprise": 1}, 422, "invalid_input"),
    ("post", "/investigations", QUERY | {"thresholds": {"min_speedup": 0}}, 422, "invalid_input"),
    ("post", "/investigations", QUERY | {"connection_id": "nope"}, 404, "not_found"),
    ("post", "/investigations", QUERY | {"mode": "ai"}, 409, "conflict"),
    ("post", "/analyze", QUERY | {"sql": "SELECT pg_sleep(9)"}, 422, "unsafe_sql"),
    ("post", "/analyze", QUERY | {"sql": "SELECT nope FROM orders"}, 422, "source_error"),
    ("get", "/investigations/doesnotexist", None, 404, "not_found"),
    ("post", "/connections/test", {"name": "x", "host": "127.0.0.1", "port": 1, "dbname": "x", "username": "x"}, 422, "source_error"),
    ("post", "/connections/test", {"name": "x", "host": "a b;--", "dbname": "x", "username": "x"}, 422, "invalid_input"),
    ("delete", "/connections/demo", None, 409, "conflict"),
    ("post", "/benchmarks", {"keys": ["nope"]}, 404, "not_found"),
])  # fmt: skip
def test_errors_are_structured(api: TestClient, method: str, path: str, body: Any, status: int, code: str) -> None:
    r = api.request(method, path, json=body)
    assert (r.status_code, r.json()["error"]["code"]) == (status, code), r.text
    assert r.json()["error"]["message"]


def test_token_is_required_when_configured(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(env(), "api_token", "s3cret")
    assert api.get("/overview").status_code == 401
    assert api.get("/overview", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert api.get("/overview", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert api.get("/health/live").status_code == 200


def test_keys_are_write_only(api: TestClient) -> None:
    r = api.put("/settings/llm-key", json={"provider": "openai", "key": "sk-super-secret-value"})
    assert r.status_code == 200 and "super-secret" not in r.text and r.json()["keys"]["openai"]
    assert settings_store.get_key("openai") == "sk-super-secret-value"
    assert api.delete("/settings/llm-key/openai").json()["keys"]["openai"] is None


def test_first_previews_at_the_same_moment_share_one_clone(api: TestClient) -> None:
    sandbox.cleanup("scratch_demo")
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda i: (api.post("/analyze", json=QUERY) if i % 2 else api.get("/connections/demo/schema")).status_code, range(4)))
    assert codes == [200] * 4


def test_preview_and_schema(api: TestClient) -> None:
    d = api.post("/analyze", json=QUERY).json()
    assert d["executed"] and d["plan"]["execution_ms"] > 0 and d["plan"]["root"]["type"]
    assert set(api.get("/connections/demo/schema").json()["tables"]) >= {"orders", "customers"}
    assert len(api.get("/samples").json()) >= 50


def test_full_journey_through_the_queue(api: TestClient, worker: Any) -> None:
    r = api.post("/investigations", json=QUERY | {"budget": FAST, "thresholds": LOOSE})
    assert r.status_code == 202
    iid = r.json()["id"]
    d = finished(api, f"/investigations/{iid}")
    assert d["status"] == "completed" and d["recommendation"]["winner_id"], d["error"]

    # Every stored event is replayed in order, and a reconnect continues after the last one.
    stored = api.get(f"/streams/{iid}/events").json()
    assert [e["id"] for e in stored] == sorted(e["id"] for e in stored) and stored[-1]["title"] == "Investigation completed"
    assert api.get(f"/streams/{iid}/events", params={"after": stored[2]["id"]}).json() == stored[3:]

    race = api.post(f"/investigations/{iid}/race", json={}).json()
    done = finished(api, f"/races/{race['id']}")
    assert done["status"] == "completed", done["error"]
    for side in ("original", "optimized"):
        assert len(done["result"]["laps"][side]) == done["laps"] and all(x["ms"] > 0 for x in done["result"]["laps"][side])

    win = d["recommendation"]["winner_id"]
    assert api.post(f"/candidates/{win}/workload").status_code == 202
    w = wait_for(lambda: (x := api.get(f"/candidates/{win}").json()["workload"]) and x["status"] != "running" and x, 120)
    assert w["status"] == "completed" and w["reads"] and w["writes"]["ops"], w

    assert api.post(f"/investigations/{iid}/decision", json={"decision": "adopted", "note": "ship it"}).json()["decision"] == "adopted"
    md = api.get(f"/investigations/{iid}/report")
    assert md.headers["content-type"].startswith("text/markdown") and "CREATE INDEX" in md.text and "DROP INDEX" in md.text
    assert any(x["root_id"] == iid for x in api.get("/history").json())
    assert api.get("/overview").json()["improved"] >= 1
    assert api.get("/memory/strategies").json()
    assert api.post("/memory/search", json=QUERY).json()[0]["similarity"] > 0.8


def test_live_stream_delivers_ticks(api: TestClient, worker: Any) -> None:
    """The in-process client buffers streams, so this one goes through a real server."""
    import httpx
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, port=8099, log_level="error", lifespan="off"))
    threading.Thread(target=server.run, daemon=True).start()
    wait_for(lambda: server.started, 10)
    iid = api.post("/investigations", json=QUERY | {"budget": FAST}).json()["id"]
    kinds: list[str] = []
    with httpx.stream("GET", f"http://127.0.0.1:8099/streams/{iid}/live", timeout=60) as r:
        for line in r.iter_lines():
            if line.startswith("data: "):
                e = json.loads(line[6:])
                kinds.append(e["kind"])
                if e["kind"] == "status" and "completed" in e["title"]:
                    break
    server.should_exit = True
    assert "tick" in kinds and "verdict" in kinds


SLOW = QUERY | {"sql": "SELECT p.category_id, count(DISTINCT o.customer_id) AS buyers FROM order_items i JOIN orders o ON o.id = i.order_id JOIN products p ON p.id = i.product_id GROUP BY 1 ORDER BY 1",
                "budget": {"measure_seconds": 8, "min_runs": 40, "max_runs": 100, "warmup_runs": 1}}  # fmt: skip


def test_cancellation_stops_the_work_and_cleans_up(api: TestClient, worker: Any) -> None:
    iid = api.post("/investigations", json=SLOW).json()["id"]
    wait_for(lambda: api.get(f"/investigations/{iid}").json()["stage"] in ("investigation", "hypotheses", "experiments"), 30)
    assert api.post(f"/investigations/{iid}/cancel").status_code == 200
    d = finished(api, f"/investigations/{iid}")
    assert d["status"] == "cancelled"
    assert api.post(f"/investigations/{iid}/cancel").status_code == 409
    wait_for(lambda: not leftovers(iid), 10)


def leftovers(iid: str) -> list[Any]:
    with sandbox.admin() as c:
        return c.execute("SELECT datname FROM pg_database WHERE datname LIKE %s", (f"%{iid}%",)).fetchall()


def test_killed_worker_resumes_from_its_checkpoint(api: TestClient) -> None:
    first = start_worker()
    iid = api.post("/investigations", json=SLOW).json()["id"]
    wait_for(lambda: api.get(f"/investigations/{iid}").json()["stage"] == "experiments", 60)
    os.killpg(first.pid, signal.SIGKILL)
    first.wait()
    assert api.get(f"/investigations/{iid}").json()["status"] == "running"
    second: subprocess.Popen[bytes] = start_worker()
    try:
        d = finished(api, f"/investigations/{iid}")
    finally:
        second.terminate()
        second.wait(20)
    assert d["status"] == "completed", d["error"]
    titles = [e["title"] for e in api.get(f"/streams/{iid}/events").json()]
    assert "Resumed from the last checkpoint" in titles
    assert titles.count("Captured the execution plan") == 1  # finished steps are not repeated
    assert all(c["status"] in ("accepted", "rejected") for c in d["items"])


def test_snapshot_refresh_runs_in_the_background(api: TestClient, worker: Any) -> None:
    before = api.get("/connections").json()[0]["snapshot_at"]
    assert api.post("/connections/demo/snapshot").status_code == 202
    after = wait_for(lambda: (c := api.get("/connections").json()[0])["snapshot_status"] == "ready" and c["snapshot_at"] != before and c, 60)
    assert after["snapshot_bytes"] > 0
