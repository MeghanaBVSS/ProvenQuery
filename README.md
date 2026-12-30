<h1 align="center">ProvenQuery</h1>

<p align="center"><b>An autonomous database performance engineer that has to prove its advice.</b></p>

<p align="center">
<a href="../../actions/workflows/ci.yml"><img src="../../actions/workflows/ci.yml/badge.svg" alt="CI"></a>
<img src="https://img.shields.io/badge/python-3.12-3776ab" alt="Python 3.12">
<img src="https://img.shields.io/badge/next.js-typescript-black" alt="Next.js and TypeScript">
<img src="https://img.shields.io/badge/postgresql-16-336791" alt="PostgreSQL 16">
<img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license">
</p>

Give ProvenQuery a slow PostgreSQL query. It reads the plan, forms hypotheses, builds a private copy of the database for each idea, measures it, tries to prove it wrong, and recommends only what survives. Every rejected idea is kept with the evidence against it.

![Results page of a finished investigation](docs/images/results.png)

## Results

Measured on a 215 MB synthetic shop with 59 slow queries, several of them written to trick an optimizer. One run, deterministic mode, no query left out. The [full report](docs/BENCHMARK.md) has the environment, the method and every query.

| | ProvenQuery | One-shot advice, untested |
| --- | ---: | ---: |
| Queries improved within the limits | **53 of 59** | 37 of 59 |
| Median speedup, all queries (no change counts as 1x) | **18.4x** | 4.6x |
| Recommendations that return wrong results | **0 found** | 3 |
| Recommendations that cost more than the write or storage limit | **0** | 3 |
| Recommendations slower than the original | **0** | 3 |
| New index storage | 461 MB | **204 MB** |

Of 203 candidates, 121 passed. The audit stopped 20 that returned wrong rows and 11 that were too expensive for writes or storage.

"One-shot advice" is a static advisor that takes the top rewrite rule and an index per filtered column, then is scored by the same audit. It is not a comparison with a commercial product. ProvenQuery buys its extra speed with more index storage.

The benchmark also tested ProvenQuery. Two earlier full runs exposed verdicts that were too generous: an index that saved under a microsecond, and a rewrite that passed on timing noise. Both rules were tightened and the published run was made with the final code.

### Case study: 760 ms to 2.7 ms

```sql
SELECT c.id, c.full_name,
       (SELECT count(*) FROM orders o WHERE o.customer_id = c.id) AS order_count,
       (SELECT max(o.created_at) FROM orders o WHERE o.customer_id = c.id) AS last_order
FROM customers c
WHERE c.segment = 'vip' AND c.country = 'US'
```

The plan showed two subqueries that each scan all orders once per customer, 11.6 million rows to keep 174. Six candidates were tested:

| Candidate | Speedup | Verdict |
| --- | ---: | --- |
| Index `orders (customer_id)` | 277x | **Recommended.** 2.2 MB, writes at most 27% slower |
| Covering index with `created_at` | 267x | Accepted, but nearly three times the size for no gain |
| Join to a pre-aggregated subquery | 8.6x | Accepted |
| The same, with an index on `customers` | 9.4x | Accepted |
| Inner join to the pre-aggregated subquery | 8.7x | **Rejected.** Customers without orders disappear, 6 of 58 rows |
| The same, with an index on `customers` | 9.0x | **Rejected.** Same 6 rows missing |

![The rows that the rejected rewrite loses](docs/images/wrong.png)

### Case study: 379x faster and still rejected

```sql
SELECT id, email, full_name FROM customers WHERE lower(email) = 'user1505@example.com'
```

| Candidate | Speedup | Verdict |
| --- | ---: | --- |
| Compare `email` directly, with an index | 379x | **Rejected.** The stored address has capital letters, so the only matching row is lost |
| Compare `email` directly | 4.7x | **Rejected.** Same reason |
| Index on `lower(email)` | 320x | **Rejected.** Correct, but inserts became 103% slower and the limit is 100% |

ProvenQuery recommended keeping the query. The last candidate is a business decision: anyone who can afford slower inserts can raise the limit and run it again. The one-shot advisor recommended the first one.

## How it works

```mermaid
flowchart LR
  Q([Slow query]) --> I[Investigator<br/>plan, bottlenecks]
  I --> M[Memory<br/>similar past experiments]
  M --> S[Strategist<br/>competing hypotheses]
  S --> E[Experiment engineer<br/>private clone per idea,<br/>paired measurement]
  E --> A[Safety auditor<br/>results, probes,<br/>write cost, storage]
  A -->|rejected| G[(Graveyard)]
  A -->|all rejected| S
  A -->|survives| R[Recommendation<br/>script and rollback]
  R --> M
  G --> M
```

1. **Isolate.** A read-only role dumps the source into a frozen template on a separate PostgreSQL server. Every candidate gets its own file-level clone.
2. **Measure.** The original and the candidate alternate in A B B A order. The whole bootstrap 95% interval of the speedup has to be above the limit, with a Mann-Whitney p below 0.05 and a minimum saving in milliseconds.
3. **Attack.** Results are compared as multisets, so duplicates and NULLs count. Rewrites are compared again after the data is changed to break them: NULLs injected, rows duplicated, children deleted, boundary values planted, tables emptied.
4. **Charge for it.** INSERT, UPDATE and DELETE are timed with and without each new index, and storage is counted.
5. **Decide in code.** The verdict compares numbers with limits. No model output reaches it.

The workflow is a LangGraph state machine whose state is checkpointed in PostgreSQL, so a killed worker resumes where it stopped. See [Architecture](docs/ARCHITECTURE.md).

## Features

| | |
| --- | --- |
| **Live investigation workspace** | Plan, experiments and agent decisions as they happen. Each dot is one timed run. |
| **Query Race** | Both versions run at the same moment. Replays are labelled as replays, and the verified number is shown next to the race. |
| **The Graveyard** | Rejected ideas with the reason they looked right and the rows that prove them wrong. |
| **Time Machine** | Versions of a query, what was tried, what was adopted, and the rollback script. |
| **Workload impact** | Measures how one index affects related reads and writes. |
| **Optimization memory** | Structural embeddings in pgvector. Past failures lower an idea's priority but never its chance of a fair test. |
| **Benchmark Lab** | Runs the suite, exports a report, and compares with untested advice. |

<table>
<tr><td><img src="docs/images/workspace.png" alt="Live investigation workspace"></td><td><img src="docs/images/graveyard.png" alt="The Graveyard"></td></tr>
<tr><td><img src="docs/images/race.png" alt="Query Race"></td><td><img src="docs/images/benchmark.png" alt="Benchmark Lab"></td></tr>
<tr><td><img src="docs/images/overview.png" alt="Overview"></td><td><img src="docs/images/studio-light.png" alt="Query Studio in light mode"></td></tr>
</table>

## Run it

The demo needs no API key. Pick one of three ways, then follow the [five minute walkthrough](docs/DEMO.md).

### In the browser, nothing to install

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/MeghanaBVSS/ProvenQuery)

Choose **Create codespace** and wait for the setup to finish. The app opens in a new tab. If it does not, open the **Ports** tab and click the address next to port 3000. Stop the codespace at [github.com/codespaces](https://github.com/codespaces) when you are done, because running time counts against your free monthly quota.

### On your machine without Docker

About 500 MB for the project folder, plus PostgreSQL, Redis and uv, and 200 MB for Node.js if yours is older than version 22. Works on macOS and Ubuntu 24.04, also inside WSL on Windows.

```bash
git clone https://github.com/MeghanaBVSS/ProvenQuery.git
cd ProvenQuery

scripts/install-ubuntu.sh                                  # Ubuntu or WSL
brew install uv node redis postgresql@18 pgvector   # macOS

scripts/start.sh
```

Open http://localhost:3000. Ctrl-C stops everything, including its databases. It runs its own PostgreSQL clusters in `.local/` and leaves any existing one alone. This way uses the small dataset (20 MB). Set `PQ_DATASET_SIZE=medium` before the first start for the size used in the benchmark. To work on the code, use `scripts/dev.sh`, which reloads on changes.

### With Docker

```bash
docker compose up --build
```

Open http://localhost:3000. The first start generates the demo shop (215 MB). Set `PQ_DATASET_SIZE=small` for a faster start.

### Two modes

| | Deterministic (default) | AI |
| --- | --- | --- |
| Hypotheses | 18 rewrite rules and index analysis | The same, plus proposals from Claude, GPT or Gemini |
| Summary | Template | Written by the model. Discarded if it contains a number that is not in the evidence |
| Measurement, audit, verdict | Same code | Same code |
| Needs | Nothing | An API key, set in Settings or `.env` |

The active mode is always visible in the app and stored with every investigation.

### Configuration

Every variable has a local default. See [.env.example](.env.example).

| Variable | Purpose |
| --- | --- |
| `PQ_SECRET_KEY` | Encrypts stored passwords and API keys. Required in production |
| `PQ_API_TOKEN` | Shared token between the web server and the API |
| `PQ_DATASET_SIZE` | `small`, `medium` or `large` |
| `PQ_WEB_PORT` | Port of the web app |
| `PQ_ANTHROPIC_API_KEY`, `PQ_OPENAI_API_KEY`, `PQ_GEMINI_API_KEY` | AI mode |
| `POSTGRES_PASSWORD`, `PQ_*_PASSWORD` | Database roles in Docker Compose |

## Security model

SQL parsing is the first line and is not trusted to be the last.

- The source is only ever read, by a role that has SELECT and nothing else.
- Candidates run on a separate server with a restricted role. In Docker Compose it cannot reach the source or the internet.
- Only one SELECT and plain `CREATE INDEX` statements pass an AST allowlist, and the extended protocol refuses a second statement.
- Queries run in read-only sessions with time, memory and temp-file limits.
- Text from the database is passed to a model as delimited data. A model that is fooled can still only propose, and every proposal takes the same tests.
- ProvenQuery never applies a change to your database. It gives you the script and the rollback.

Details and failure handling are in [Architecture](docs/ARCHITECTURE.md#security-model).

## Tests

```bash
scripts/test.sh unit          # parsing, rewrites, plans, policy, agent routing, providers
scripts/test.sh integration   # real PostgreSQL: isolation, equivalence, workflow, crash recovery, API
scripts/test.sh e2e           # Playwright: full journeys and WCAG A/AA checks
```

There are 132 unit, 75 integration and 11 browser tests. [CI](.github/workflows/ci.yml) runs all of them and then optimizes a query through the Docker Compose stack.

## Trade-offs

| Decision | Gain | Cost |
| --- | --- | --- |
| Clone the data instead of using hypothetical indexes | Real timings and real result checks | Needs disk and a snapshot, so it suits databases up to tens of gigabytes |
| One experiment at a time | Timings that can be trusted | Throughput |
| Search for counterexamples instead of a proof | Works on any SQL PostgreSQL accepts | Passing is strong evidence, not a guarantee |
| Rules that can be wrong | The audit is tested on plausible mistakes | More candidates to run |
| Feature-hash embeddings | Reproducible, offline, free | No understanding of names or business meaning |

## Limitations

- **AI mode has not been run against a live provider.** No API key was available during development. The three clients are tested against local stub servers and the workflow against a scripted model. All published results are from deterministic mode.
- The suite and the rules were written by the same author, on a synthetic dataset. Expect lower gains on queries it has not seen.
- Timings are for a warm cache on one machine. Speedups depend on data size and hardware.
- Write cost is measured one statement at a time, without concurrent traffic.
- There are no user accounts. Put an authenticating proxy in front before exposing it.
- Source databases must be PostgreSQL 16 or older. Only the `public` schema is copied, without extensions beyond the standard set.
- The Google Cloud recipe is documented but has not been deployed.

## Documentation

[Architecture](docs/ARCHITECTURE.md) · [API](docs/API.md) · [Database schema](docs/DATABASE.md) · [Benchmark report](docs/BENCHMARK.md) · [Demo walkthrough](docs/DEMO.md) · [Deployment](docs/DEPLOYMENT.md) · [Project status](PROJECT_STATUS.md)

## Stack

Python 3.12, FastAPI, LangGraph, Celery, Redis, SQLGlot, PostgreSQL 16, pgvector · Next.js, TypeScript, Tailwind, shadcn/ui, Framer Motion, Recharts, Monaco · Docker Compose, GitHub Actions, Pytest, Playwright

## Contributing

Contributions are welcome. The unit tests need only uv and Python 3.12, no database. [CONTRIBUTING.md](CONTRIBUTING.md) covers the setup, the checks and how to add a rewrite rule. Report security problems [privately](SECURITY.md).

## License

[MIT](LICENSE)
