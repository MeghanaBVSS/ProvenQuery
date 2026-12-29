"""Markdown reports for benchmark runs and single investigations."""

from typing import Any

from sqlalchemy import select

from provenquery.benchmark.queries import suite_position
from provenquery.db.models import BenchmarkResult, BenchmarkRun, Candidate, Investigation
from provenquery.db.session import session
from provenquery.errors import NotFound


def _mb(b: float) -> str:
    return f"{b / 1048576:,.1f} MB"


def _cell(text: Any) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ")


def markdown(run_id: str) -> str:
    with session() as s:
        run = s.get(BenchmarkRun, run_id)
        rows = list(s.scalars(select(BenchmarkResult).where(BenchmarkResult.run_id == run_id)))
    rows.sort(key=lambda r: suite_position(r.query_key))
    if run is None or not run.summary or not run.environment:
        raise NotFound("This run has no results yet")
    m, e, b, t = run.summary, run.environment, run.config["run"]["budget"], run.config["run"]["thresholds"]
    pg, n = e["postgres"], m["naive"]
    lines = [
        "# ProvenQuery benchmark report", "",
        f"Run `{run.id}` on {run.created_at:%Y-%m-%d}, {run.mode} mode, status {run.status}. Every number below was measured in this run.", "",
        "## Results", "", "| Metric | Value |", "| --- | --- |",
        f"| Queries in the suite / eligible / failed | {m['queries']} / {m['eligible']} / {m['failed']} |",
        f"| Improved / unchanged | {m['improved']} / {m['unchanged']} |",
        f"| Median speedup, all eligible queries (unchanged = 1x) | {m['median_speedup_all']}x |",
        f"| Geometric mean speedup, all eligible queries | {m['geomean_speedup_all']}x |",
        f"| Median speedup, improved queries only | {m['median_speedup_improved']}x |",
        f"| Candidates tested / accepted | {m['candidates']} / {m['accepted']} ({m['acceptance_rate'] * 100:.0f}%) |",
        f"| Correctness failures caught | {m['correctness_failures']} |", f"| Write regressions caught | {m['write_regressions']} |", f"| Storage limit violations caught | {m['storage_rejections']} |",
        f"| Index storage of all winners | {_mb(m['winner_index_bytes'])} |", f"| Total experiment time | {m['seconds'] / 60:.1f} min |",
        f"| LLM tokens (input / output) and cost | {m['input_tokens']:,} / {m['output_tokens']:,}, ${m['cost_usd']} |", "",
        "Rejections by reason: " + (", ".join(f"{k} {v}" for k, v in sorted(m["rejections"].items(), key=lambda x: -x[1])) or "none") + ".", "",
        "## Comparison with a non-agent baseline", "",
        f"The baseline ({n['source']}) gives one recommendation per query without running anything. Its advice was then scored with the same measurements and the same audit.", "",
        "| Outcome | Queries |", "| --- | --- |", *[f"| {k.replace('_', ' ')} | {v} |" for k, v in sorted(n["outcomes"].items(), key=lambda x: -x[1])], "",
        f"Median speedup over all eligible queries, counting advice that fails the audit as 1x: {n['median_speedup_all']}x. Index storage of all its advice: {_mb(n['index_bytes'])}.", "",
        "## Environment", "", "| Item | Value |", "| --- | --- |",
        f"| CPU | {e['cpu']}, {e['cores']} cores |", f"| Memory | {e['memory_gb']} GB |", f"| OS | {e['os']} |", f"| PostgreSQL | {pg['server_version']} |",
        *[f"| {k} | {v} |" for k, v in pg.items() if k != "server_version"],
        f"| Dataset | {_mb(e['dataset_bytes'])}, seed {e['seed']}, {', '.join(f'{k} {v:,}' for k, v in e['rows'].items())} |", f"| Cache | {e['cache']} |",
        f"| Runs per side | {b['min_runs']} to {b['max_runs']}, target {b['measure_seconds']} s per candidate, {b['warmup_runs']} warm-ups |",
        f"| Limits | 95% interval of the speedup >= {t['min_speedup']}x, saving >= {t.get('min_saving_ms', 0)} ms, write regression <= {t['max_write_regression_pct']}%, index <= {t['max_storage_overhead_pct']}% of its table |", "",
        "## Every query", "", "| Query | Category | Baseline ms | Optimized ms | Speedup | Winning strategy | Non-agent advice |", "| --- | --- | ---: | ---: | ---: | --- | --- |",
    ]  # fmt: skip
    for r in rows:
        adv = (r.naive or {}).get("outcome", "not run")
        spd = (r.naive or {}).get("speedup")
        lines.append(f"| {_cell(r.title)} | {r.category} | {r.baseline_ms or 0:,.2f} | {f'{r.optimized_ms:,.2f}' if r.optimized_ms is not None else 'unchanged'} | {f'{r.speedup:,.2f}x' if r.speedup else '1x'} | "
                     f"{r.strategy or ('failed' if r.outcome == 'failed' else 'none accepted')} | {adv.replace('_', ' ')}{f' ({spd:,.2f}x)' if spd and adv != 'no_advice' else ''} |")  # fmt: skip
    lines += ["", "## Method", "",
              "1. The dataset is generated from a fixed seed, copied once into a template database, vacuumed, frozen and analyzed.",
              "2. Each candidate gets its own file-level clone of the template on a separate PostgreSQL server that runs one experiment at a time.",
              "3. After warm-up, original and candidate alternate (A B B A). Durations are the server's Execution Time with per-node timing off, so they exclude planning, transfer and client time.",
              "4. A candidate passes only if the whole bootstrap 95% interval of the median speedup is above the limit, with a Mann-Whitney p below 0.05 and a minimum saving in milliseconds.",
              "5. Results are compared as multisets with EXCEPT ALL and as sequences when the query is ordered. Rewrites are compared again after NULL, duplicate, boundary and empty-table mutations.",
              "6. Write cost is the median of nine rolled-back INSERT, UPDATE and DELETE batches, with and without the new indexes.",
              "7. No query is excluded. Queries without an accepted candidate stay in the median as 1x.", ""]  # fmt: skip
    return "\n".join(lines)


def investigation_markdown(iid: str) -> str:
    with session() as s:
        inv = s.get(Investigation, iid)
        cands = list(s.scalars(select(Candidate).where(Candidate.investigation_id == iid).order_by(Candidate.ordinal)))
    if inv is None or not inv.recommendation:
        raise NotFound("This investigation has no result yet")
    r = inv.recommendation
    out = [f"# {inv.title}", "", f"Version {inv.version}, {inv.mode} mode, {inv.created_at:%Y-%m-%d %H:%M} UTC, id `{inv.id}`", "", f"## {r['headline']}", "", r["summary"], "", "## Original query", "", "```sql", inv.sql, "```", ""]
    if r.get("winner_id"):
        out += ["## Implementation", "", "```sql", r["implementation"], "```", "", "## Rollback", "", "```sql", r["rollback"], "```", ""]
    out += ["## Findings", "", *[f"- **{f['title']}** ({f['severity']}). {f['detail']}" for f in inv.findings or []], "", "## Candidates", "", "| # | Candidate | Verdict | Speedup | 95% CI | Worst write change | Index size | Reason |", "| ---: | --- | --- | ---: | --- | ---: | ---: | --- |"]
    for c in cands:
        m, w, st = c.measurement or {}, c.writes or {}, c.storage or {}
        out.append(f"| {c.ordinal} | {_cell(c.title)} | {c.status} | {f'{c.speedup:.2f}x' if c.speedup else ''} | {f'{m['ci_low']:.2f}x to {m['ci_high']:.2f}x' if m else ''} | {f'{w['worst_regression_pct']:+.0f}%' if w else ''} | {_mb(st['index_bytes']) if st.get('index_bytes') else ''} | {_cell(c.reason)} |")
    return "\n".join([*out, ""])
