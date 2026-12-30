# Contributing

Bug reports, new rewrite rules, tests and documentation fixes are all welcome. For anything bigger than a small fix, open an issue first so that we can agree on the approach before you spend time on it.

New here? Look for issues labelled [`good first issue`](https://github.com/MeghanaBVSS/ProvenQuery/labels/good%20first%20issue). Comment on one before you start, so that two people do not do the same work.

## Set up

Most backend changes need only [uv](https://docs.astral.sh/uv/) and Python 3.12. No database, no Docker, no API key.

```bash
git clone https://github.com/YOUR-NAME/ProvenQuery.git   # your fork
cd ProvenQuery
scripts/test.sh unit
```

The unit tests finish in seconds once the dependencies are installed.

To run the whole app, install PostgreSQL with pgvector, Redis and Node.js 22 as described in the [README](README.md#on-your-machine-without-docker), then:

```bash
PQ_DATASET_SIZE=small scripts/dev.sh
```

Open http://localhost:3000. It uses its own databases in `.local/` and leaves any existing ones alone.

## Checks before a pull request

CI runs all of these. Run the ones for the part you changed.

| Changed | Run |
| --- | --- |
| Backend | `scripts/test.sh unit`, then in `backend/`: `uv run ruff check provenquery tests` and `uv run mypy provenquery` |
| Experiments, safety, API or database | The same, and `scripts/test.sh integration` |
| Frontend | In `frontend/`: `npm ci`, `npm run lint`, `npm run typecheck`, `npm run build` |
| A user journey | `scripts/test.sh e2e` |

Integration and browser tests need PostgreSQL with pgvector and Redis. If you cannot run them, say so in the pull request and let CI do it.

Do not run `ruff format` on whole files. Parts of the code keep long lines on purpose, and reformatting hides the real change in the diff.

## Where things are

| To change | Look in |
| --- | --- |
| Rewrite rules | `backend/provenquery/sqlanalysis/rewrites.py` |
| Index suggestions | `backend/provenquery/sqlanalysis/indexes.py` |
| What is read from a query plan | `backend/provenquery/inspection/plan.py` |
| How results are compared and attacked | `backend/provenquery/safety/` |
| Benchmark queries | `backend/provenquery/benchmark/queries.py` |
| Pages and components | `frontend/app/`, `frontend/components/` |

[Architecture](docs/ARCHITECTURE.md) explains how the parts fit together.

## Adding or extending a rewrite rule

A rule is a function that takes the parsed query and the catalog and yields `Rewrite` objects. `case_folding` in `rewrites.py` is a short one to start from.

1. **Work on a copy.** Start with `tree.copy()`. A test checks that no rule changes the original.
2. **Be honest about `sound`.** Leave it `True` only if the catalog proves the rewrite always returns the same rows. Otherwise set `sound=False` and name the assumption in `risks`. A rule that can be wrong is welcome, because the audit exists to catch it. A rule that wrongly claims to be sound is a bug.
3. **Register it** in `RULES` at the end of the file.
4. **Label it.** Add a readable name for the strategy in `frontend/lib/utils.ts`.
5. **Test it** in `backend/tests/unit/test_rewrites.py`: one query where it fires, with the right `sound` value, and at least one similar query where it must not.
6. **Update the count.** The number of rules appears in `README.md`, `PROJECT_STATUS.md`, `docs/ARCHITECTURE.md` and `frontend/app/settings/page.tsx`. Extending an existing rule does not change it.

Think about NULLs, duplicate rows, empty tables and ties in the ordering. That is where rewrites usually go wrong.

## Rules that do not bend

- The verdict is decided in code from measurements. No model output may reach it.
- The source database is only ever read.
- Missing evidence never counts as a pass.
- Published numbers come from a real run, with nothing left out.

## Pull requests

- One topic per pull request, with a test for any change in behaviour.
- Say what changed and how you checked it.
- Using AI tools is fine. You are responsible for the result, so read it, run it and be ready to explain it.

By contributing you agree that your work is released under the [MIT license](LICENSE).

## Conduct

Be kind, assume good intent, and criticise code rather than people. Harassment and personal attacks are not accepted, and the maintainer may remove comments or block accounts because of them.

## Security problems

Do not open a public issue. See [SECURITY.md](SECURITY.md).
