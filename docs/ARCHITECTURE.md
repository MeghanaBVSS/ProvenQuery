# Architecture

## System

```mermaid
flowchart LR
  browser([Browser]) --> web[Next.js<br/>UI and same-origin proxy]
  web -->|REST, SSE| api[FastAPI]
  api --> meta[(PostgreSQL + pgvector<br/>metadata, trace, memory, checkpoints)]
  api -->|jobs| redis[(Redis)]
  redis --> worker[Celery worker<br/>LangGraph workflow]
  worker -->|live ticks| redis
  worker --> meta
  source[(Source database<br/>SELECT-only role)] -->|pg_dump| template
  subgraph sandbox [Separate sandbox server]
    template[(Frozen template)] -->|file-level clone| c1[(Candidate 1)]
    template --> c2[(Candidate 2)]
  end
  worker --> sandbox
  worker -.->|AI mode only| llm[Anthropic, OpenAI or Gemini]
```

| Part | Responsibility |
| --- | --- |
| `frontend/` | UI. The browser only talks to its own origin. The proxy adds the API token on the server side and streams events. |
| `provenquery/api` | Validation, reads, and queueing. It never runs an experiment. |
| `provenquery/tasks` | Celery jobs: investigation, race, workload, benchmark, snapshot. One at a time, because parallel experiments would disturb each other's timings. |
| `provenquery/agents` | The LangGraph workflow. |
| `provenquery/sqlanalysis` | AST validation, 18 rewrite rules, index analysis, proposal ranking. |
| `provenquery/experiments` | Clones, paired measurement, write cost, workload impact, races. |
| `provenquery/safety` | Result comparison, adversarial probes, and the accept or reject policy. |
| `provenquery/memory` | Structural embeddings and recall through pgvector. |
| `provenquery/llm` | Three providers behind one structured-output call. |

## Agent workflow

```mermaid
flowchart TD
  start([Query]) --> A
  A["Investigator<br/>validate, read schema, capture plan, find bottlenecks"] --> B0
  B0["Experiment engineer<br/>baseline with warm-up"] --> M
  M["Memory<br/>recall similar experiments"] --> S
  S["Strategist<br/>rules, plus a model in AI mode"] --> E
  E["Experiment engineer<br/>fresh clone, apply, paired runs"] --> V
  V["Safety auditor<br/>results, probes, writes, storage, policy"] -->|more candidates| E
  V -->|all rejected, rounds left| S
  V -->|done| R
  R["Recommendation<br/>rank, explain, scripts, rollback"] --> P["Memory<br/>store successes and failures"]
```

Each node is a function from state to state. State is plain JSON and is checkpointed in PostgreSQL after every node, so a worker that is killed mid-run continues with the unfinished node. An integration test kills the worker with `SIGKILL` to prove it.

**What is an agent here?** The steps have separate responsibilities, tools and authority. In deterministic mode no language model runs at all. In AI mode a model does two things: it proposes candidates, and it writes the closing summary. It cannot run a tool, reach a database, skip a check or change a verdict.

## Why these choices

**A separate sandbox server instead of a schema or a transaction.** Creating an index inside a transaction on a shared server locks tables and disturbs others. A second server can run with `fsync = off`, holds no credentials worth stealing, and in Docker Compose shares no network with the source.

**File-level clones.** `CREATE DATABASE ... TEMPLATE ... STRATEGY FILE_COPY` copies a 215 MB database in about 100 ms, keeps the physical layout and statistics identical, and makes cleanup a single `DROP DATABASE`.

**Paired measurement.** Original and candidate alternate (A B B A), so drift in the host hits both. The whole bootstrap 95% interval of the median speedup has to be above the limit, because a median alone can get there by luck on a noisy host. A candidate also needs a Mann-Whitney p under 0.05 and a minimum saving in milliseconds, so 3 microseconds shaved off a primary key lookup are not a win. p95 is only reported from 20 runs upward.

**Equivalence by counterexample.** Query equivalence is undecidable in general, so ProvenQuery looks for a difference and says how hard it looked:

1. Column names and types must match.
2. Rows are compared as multisets with `EXCEPT ALL`, which keeps duplicates and NULLs. Ordered queries are also compared as sequences, with ties handled explicitly.
3. Rewrites are compared again after the data is mutated inside a transaction that is always rolled back: NULLs injected, rows duplicated, children deleted, values moved onto the query's own constants, tables emptied. Mutations that violate a constraint are skipped, because that state cannot exist.

Index-only candidates skip step 3, since an index cannot change a result.

**Rules that are allowed to be wrong.** Some rules are proven by the catalog, for example removing an unused join over a validated foreign key. Others make the assumption a hurried engineer would, such as treating a LEFT JOIN as INNER. They exist because the audit has to be tested against plausible mistakes, and because some of them are correct on a given schema.

**Structural embeddings instead of a text model.** A 256-dimension feature hash over five facets (SQL shape, schema, plan shape, bottlenecks, strategy). It needs no model, no network and no key, it is reproducible, and it matches on the shape of the problem. Recall changes a proposal's priority by at most 0.12. It never changes a verdict.

**SSE instead of WebSockets.** Data only flows one way. SSE reconnects by itself and resumes from `Last-Event-ID`, so a refresh or a dropped connection loses nothing.

## Security model

SQL parsing is the first line and is not trusted to be the last one.

| Layer | What it stops |
| --- | --- |
| AST allowlist | Anything but one SELECT. DML in CTEs, `SELECT INTO`, locking clauses, system catalogs and functions outside the allowlist. DDL is limited to plain `CREATE INDEX` on known tables. |
| Extended protocol | A second statement in the same string is refused by PostgreSQL itself. |
| Source role | `pq_reader` has SELECT and nothing else, with a read-only default, timeouts and a connection limit. The source is only read by `pg_dump` and a connection check. |
| Sandbox role | Not a superuser. No file access, no `COPY PROGRAM`, no role changes. |
| Sandbox server | Disposable data, memory, CPU, process and temp-file limits, and no route to the source or the internet in Docker Compose. |
| Read-only sessions | Measured queries run in read-only sessions with a statement timeout. |
| Policy in code | The verdict compares numbers with limits. No model output reaches it. |

Prompt injection: everything from a database goes into the prompt as JSON inside a delimited block that the data cannot close. The stronger protection is that a model that is fooled can still only return proposals, and those go through every check above. A test scripts a hostile model that answers with `DROP TABLE`, `pg_read_file` and a wrong rewrite, and all of them are rejected. Numbers in a model-written summary must occur in the evidence, or the summary is discarded.

Stored passwords and API keys are encrypted with a key from `PQ_SECRET_KEY`, are never returned by the API and are never logged. In production the service refuses to start with the development key.

**There is no user management.** The API accepts one shared token. Put the web app behind an authenticating proxy before exposing it.

## Failure handling

| Failure | Result |
| --- | --- |
| Worker dies | The task is redelivered or picked up at worker start and resumes from its checkpoint. Orphaned clones are dropped. |
| Candidate exceeds its timeout | Rejected as `timeout`, the investigation goes on. |
| PostgreSQL refuses a candidate | Rejected as `execution_error` with the server's message. |
| Verification times out or cannot apply | Rejected as `unverifiable`. Missing evidence never counts as a pass. |
| Model provider fails | A warning in the trace, and the run continues with rules. |
| Cancel | The running statement is cancelled on the server and the clones are dropped. |
