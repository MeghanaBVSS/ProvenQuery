# Database schema

The metadata database is PostgreSQL 16 with pgvector. Migrations are in `backend/provenquery/db/migrations` and run with `provenquery migrate`.

```mermaid
erDiagram
  connections ||--o{ investigations : "is analysed by"
  investigations ||--o{ candidates : tests
  investigations ||--o{ memories : teaches
  investigations ||--o{ races : "is raced in"
  candidates ||--o| memories : "is remembered as"
  candidates ||--o{ races : "runs in"
  benchmark_runs ||--o{ benchmark_results : contains
  investigations |o--o{ benchmark_results : produces
  investigations {
    text id PK
    text root_id "first version"
    text parent_id "previous version"
    int version
    text sql
    text status
    text stage
    jsonb config "thresholds and budget"
    jsonb baseline "every timed run"
    jsonb plan
    jsonb findings
    jsonb recommendation "scripts included"
    text decision "adopted or dismissed"
  }
  candidates {
    text id PK
    text strategy
    text origin "rules or llm"
    text sql
    jsonb ddl
    text status
    text rejection "reason code"
    jsonb measurement "every timed run"
    jsonb equivalence "with counterexamples"
    jsonb writes
    jsonb storage
    jsonb checks "observed against limit"
  }
  memories {
    text id PK
    vector embedding "256, HNSW cosine"
    text strategy
    text outcome
    text lesson
  }
```

| Table | Notes |
| --- | --- |
| `connections` | Source databases. `password_enc` is encrypted. |
| `investigations` | One run. Versions of a query share `root_id`. |
| `candidates` | One tested idea, accepted or rejected. The Graveyard is a filter on this table. |
| `events` | Append-only decision trace, ordered by `id` within a `stream`. |
| `memories` | One row per tested candidate, with its embedding. |
| `races` | Laps of both contestants. |
| `benchmark_runs`, `benchmark_results` | Suite runs with environment and per-query outcomes. |
| `settings` | Application settings and encrypted API keys. |
| `checkpoints*` | Owned by LangGraph. |

Evidence is stored as JSONB because it is written once, read as a whole and typed by Pydantic models in `domain/models.py`. Anything that is filtered or joined on has its own column.

## Rejection codes

`unsafe_sql`, `execution_error`, `timeout`, `schema_mismatch`, `incorrect_results`, `ordering_changed`, `probe_counterexample`, `unverifiable`, `slower`, `no_improvement`, `write_regression`, `storage_overhead`

## Demo dataset

`provenquery seed --size small|medium|large` builds nine shop tables with SQL and a fixed random seed. The same size always gives the same rows, which `provenquery fingerprint` and an integration test verify. It has skewed foreign keys, NULLs with meaning, duplicate-prone joins, correlated columns and no indexes beyond keys and a few obvious ones.

| Size | Orders | Order items | Activity logs | Bytes |
| --- | ---: | ---: | ---: | ---: |
| small | 10,000 | 22,535 | 30,000 | 20 MB |
| medium | 200,000 | 450,473 | 500,000 | 215 MB |
| large | 1,000,000 | about 2.3 million | 3,000,000 | about 1 GB |
