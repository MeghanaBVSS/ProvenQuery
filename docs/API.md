# API

FastAPI serves interactive documentation at `http://localhost:8000/docs` and the schema at `/openapi.json`. The web app reaches the same routes under `/api`.

If `PQ_API_TOKEN` is set, every route except `/health/*` needs `Authorization: Bearer <token>`.

Errors always have this shape:

```json
{ "error": { "code": "unsafe_sql", "message": "Only SELECT statements are accepted, got DELETE", "detail": {} } }
```

| Code | HTTP | Meaning |
| --- | --- | --- |
| `invalid_input` | 422 | The body or a parameter is malformed |
| `unsafe_sql` | 422 | The statement is not one allowlisted SELECT |
| `source_error` | 422 | PostgreSQL refused the query or the connection |
| `not_found` | 404 | Unknown id |
| `conflict` | 409 | Not possible in the current state |
| `unauthorized` | 401 | Missing or wrong token |

## Routes

| Route | Purpose |
| --- | --- |
| `GET /health/live`, `GET /health/ready` | Liveness, and readiness of database, Redis and sandbox |
| `GET /overview` | Totals and charts for the overview page |
| `GET /connections`, `POST /connections`, `DELETE /connections/{id}` | Source databases |
| `POST /connections/test`, `POST /connections/{id}/test` | Check a connection and what its role may do |
| `POST /connections/{id}/snapshot` | Refresh the sandbox copy |
| `POST /connections/demo/dataset` | Regenerate the demo data. Disabled in production |
| `GET /connections/{id}/schema` | Tables, columns, indexes and statistics |
| `GET /samples` | The benchmark queries |
| `POST /analyze` | Plan and findings for one query, nothing stored |
| `POST /investigations`, `GET /investigations` | Start and list |
| `GET /investigations/{id}` | Everything about one run, candidates included |
| `POST /investigations/{id}/cancel` | Stop it |
| `POST /investigations/{id}/decision` | Record `adopted` or `dismissed` with a note |
| `GET /investigations/{id}/report` | Markdown report |
| `POST /investigations/{id}/race`, `GET /races`, `GET /races/{id}`, `POST /races/{id}/cancel` | Query Race |
| `POST /candidates/{id}/workload`, `GET /candidates/{id}` | Workload impact of an index |
| `GET /graveyard`, `GET /graveyard/stats` | Rejected candidates. Filters `rejection` and `q` |
| `GET /history`, `GET /history/{root_id}` | Versions of each query |
| `GET /memory`, `GET /memory/strategies`, `POST /memory/search` | Optimization memory |
| `POST /benchmarks`, `GET /benchmarks`, `GET /benchmarks/{id}`, `/cancel`, `/report` | Benchmark runs |
| `GET /settings`, `PUT /settings`, `PUT /settings/llm-key`, `DELETE /settings/llm-key/{provider}` | Settings. Keys can be written but not read |
| `GET /streams/{id}/events?after=` | Stored trace events |
| `GET /streams/{id}/live` | The same trace as server-sent events, then live |

## Example

```bash
id=$(curl -s localhost:8000/investigations -H 'content-type: application/json' -d '{
  "connection_id": "demo",
  "sql": "SELECT id, status FROM orders WHERE customer_id = 4211",
  "thresholds": { "min_speedup": 1.5, "min_saving_ms": 0.1, "max_write_regression_pct": 100, "max_storage_overhead_pct": 60, "max_storage_mb": 1024 }
}' | jq -r .id)

curl -N localhost:8000/streams/$id/live
curl -s localhost:8000/investigations/$id | jq '.recommendation'
```

`thresholds` and `budget` are optional and fall back to the saved settings. `mode` can be `deterministic` or `ai`. `parent_id` makes the run a new version of an earlier query.

Two kinds of message arrive on a live stream. Trace events have an `id` and are stored. Ticks (`"kind": "tick"`) carry one measured run each and are not stored, because the full series is saved with the candidate.
