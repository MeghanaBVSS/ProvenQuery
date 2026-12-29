# Project status

Updated 2026-12-29.

## Done

- Autonomous workflow of six agents on LangGraph, resumable after a crash.
- Isolated sandbox server, snapshots, paired measurement, equivalence checks, adversarial probes, write and storage cost.
- 18 rewrite rules and index analysis. Optional AI mode for Anthropic, OpenAI and Gemini.
- Web app: Overview, Query Studio, live workspace, results, Query Race, Graveyard, Time Machine, Memory, Benchmark Lab, Connections and Settings, in dark and light.
- 59 query benchmark with a non-agent comparison. See [docs/BENCHMARK.md](docs/BENCHMARK.md).
- Unit, integration and browser tests, Docker Compose, CI and documentation.

## Found by the benchmark and fixed

- An index on an instant primary key lookup was accepted for saving under a microsecond. A minimum time saved is now required.
- A rewrite with no real effect passed on a noisy host because only its median cleared the limit. The whole confidence interval has to clear it now.

## Not verified

- AI mode against a live provider. No API key was available.
- The Google Cloud recipe in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
- Datasets above the medium size.

## Good next steps

1. Run the benchmark in AI mode and publish it next to the deterministic run.
2. Import the slowest queries from `pg_stat_statements`.
3. Measure write cost under concurrent traffic.
