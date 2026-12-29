"""The six agents. Each is a LangGraph node: it reads typed state, acts through tools and records evidence."""

import math
import re
import time
from collections.abc import Callable
from typing import Any

import psycopg
import structlog

from provenquery import settings_store
from provenquery.agents.state import State
from provenquery.db.models import Candidate, Investigation, Memory
from provenquery.db.session import session
from provenquery.domain.models import (
    Audit,
    CandidateKind,
    Finding,
    Measurement,
    Plan,
    Proposal,
    Rejection,
    RunConfig,
)
from provenquery.errors import Cancelled, ExperimentTimeout, LLMError, UnsafeSQL
from provenquery.events import cancel_requested, emit, tick
from provenquery.experiments import measure, sandbox, writes
from provenquery.inspection.catalog import Catalog, load
from provenquery.inspection.plan import analyse
from provenquery.llm import prompts, providers
from provenquery.memory import store
from provenquery.memory.embedding import embed
from provenquery.safety import policy
from provenquery.safety.equivalence import compare
from provenquery.safety.probes import Prober
from provenquery.sqlanalysis import strategist
from provenquery.sqlanalysis.text import base_tables, fingerprint, normalise
from provenquery.sqlanalysis.validator import validate_ddl, validate_select

log = structlog.get_logger(__name__)
A, B, C, D, E, F = "investigator", "strategist", "experimenter", "auditor", "memory", "recommender"


def checker(stream: str) -> Callable[[], None]:
    """Cancellation check, throttled so that it costs nothing next to a measurement."""
    last = 0.0

    def check() -> None:
        nonlocal last
        if time.monotonic() - last > 0.2:
            last = time.monotonic()
            if cancel_requested(stream):
                raise Cancelled("Cancelled by the user")

    return check


def base_db(state: State) -> str:
    return f"{sandbox.PREFIX}{state['investigation_id']}_base"


def cand_db(state: State, cid: str) -> str:
    return f"{sandbox.PREFIX}{state['investigation_id']}_{cid[:8]}"


def ensure_base(state: State) -> str:
    name = base_db(state)
    if not sandbox.exists(name):
        ms = sandbox.clone(state["template"], name)
        emit(state["investigation_id"], C, "tool", "Created the baseline sandbox", f"File-level clone in {ms:.0f} ms", tool="sandbox.clone", database=name)
    return name


def update(state: State, **values: Any) -> None:
    with session() as s:
        inv = s.get(Investigation, state["investigation_id"])
        assert inv is not None
        for k, v in values.items():
            setattr(inv, k, v)


def _catalog(state: State) -> Catalog:
    with sandbox.connect(ensure_base(state), state["investigation_id"], 30) as c:
        return load(c)


def config(state: State) -> RunConfig:
    return RunConfig.model_validate(state["config"])


# Agent A
def investigate(state: State) -> State:
    sid = state["investigation_id"]
    update(state, stage="investigation")
    checker(sid)()
    tree = validate_select(state["sql"])
    emit(sid, A, "tool", "Validated the statement", "One read-only SELECT, all functions on the allowlist", tool="sql.validate")
    cat = _catalog(state)
    tables = [t for t in base_tables(tree) if t in cat.tables]
    emit(sid, A, "tool", f"Read schema and statistics for {len(tables)} table{'s' if len(tables) != 1 else ''}",
         "; ".join(f"{t}: {cat.tables[t].rows:,.0f} rows, {len(cat.tables[t].indexes)} indexes" for t in tables), tool="catalog.load")  # fmt: skip
    cfg = config(state)
    with sandbox.measuring(), sandbox.connect(base_db(state), sid, cfg.budget.statement_timeout_s) as c:
        try:
            measure.run_once(c, state["sql"])
            plan = measure.explain_plan(c, state["sql"])
        except ExperimentTimeout as e:
            checker(sid)()
            raise ExperimentTimeout(f"The original query did not finish within {cfg.budget.statement_timeout_s:.0f} s. Raise the statement timeout in the experiment budget") from e
    emit(sid, A, "tool", "Captured the execution plan", f"{plan.execution_ms:,.1f} ms with node timing, {plan.hit_blocks + plan.read_blocks:,} buffers", tool="explain.analyze")
    findings = analyse(plan)
    for f in findings:
        emit(sid, A, "finding", f.title, f.detail, code=f.code, severity=f.severity, node_id=f.node_id)
    out: State = {"plan": plan.model_dump(mode="json"), "findings": [f.model_dump(mode="json") for f in findings]}
    update(state, plan=out["plan"], findings=out["findings"])
    return out


# Agent C, first half
def establish_baseline(state: State) -> State:
    sid = state["investigation_id"]
    cfg = config(state)
    with sandbox.measuring(), sandbox.connect(ensure_base(state), sid, cfg.budget.statement_timeout_s) as c:
        series = measure.baseline(c, state["sql"], cfg.budget, checker(sid))
    emit(sid, C, "measurement", f"Baseline: {series.median_ms:,.2f} ms median", f"{len(series.runs_ms)} runs after {max(cfg.budget.warmup_runs, 1)} warm-ups, standard deviation {series.stdev_ms:,.2f} ms",
         tool="measure.baseline", median_ms=series.median_ms, runs=len(series.runs_ms))  # fmt: skip
    update(state, baseline=series.model_dump(mode="json"))
    return {"baseline": series.model_dump(mode="json")}


# Agent E, recall
def recall(state: State) -> State:
    sid = state["investigation_id"]
    update(state, stage="hypotheses")
    vec = embed(state["sql"], _catalog(state), Plan.model_validate(state["plan"]), [Finding.model_validate(f) for f in state["findings"]])
    matches = store.recall(vec, exclude=sid)
    if matches:
        ok = sum(m["outcome"] == "accepted" for m in matches)
        emit(sid, E, "memory", f"Recalled {len(matches)} similar experiments", f"{ok} succeeded and {len(matches) - ok} were rejected. They only influence the order of testing.",
             tool="memory.search", matches=[{k: m[k] for k in ("id", "strategy", "outcome", "similarity", "speedup")} for m in matches[:6]])  # fmt: skip
    else:
        emit(sid, E, "memory", "No similar experiments on record", tool="memory.search")
    return {"matches": matches}


# Agent B
def _llm_proposals(state: State, cat: Catalog, planned: list[Proposal]) -> tuple[list[Proposal], dict[str, Any]]:
    sid = state["investigation_id"]
    usage = dict(state.get("usage") or {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "calls": 0})
    cfg = settings_store.load().llm
    tree = validate_select(state["sql"])
    payload = {
        "query": state["sql"],
        "schema": {
            t: {"rows": cat.tables[t].rows, "columns": {c.name: f"{c.type}{'' if c.nullable else ' not null'}" for c in cat.tables[t].columns},
                "indexes": [i.definition for i in cat.tables[t].indexes], "foreign_keys": [f"{fk.columns} -> {fk.ref_table}{fk.ref_columns}" for fk in cat.tables[t].foreign_keys]}
            for t in base_tables(tree) if t in cat.tables
        },
        "findings": [{k: f[k] for k in ("code", "severity", "title", "detail")} for f in state["findings"]],
        "similar_experiments": [{k: m[k] for k in ("strategy", "outcome", "rejection", "speedup", "lesson")} for m in state.get("matches", [])[:5]],
        "already_planned": [{"title": p.title, "ddl": p.ddl} for p in planned],
        "already_rejected": [{k: t[k] for k in ("title", "reason", "ddl")} for t in state.get("tested", []) if t["status"] == "rejected"],
        "write_regression_limit_pct": config(state).thresholds.max_write_regression_pct,
    }  # fmt: skip
    answer, used = providers.create(cfg).generate(prompts.STRATEGIST, prompts.data_block(payload), prompts.LLMProposals)
    cost = providers.cost_usd(cfg, used)
    usage["input_tokens"] += used.input_tokens
    usage["output_tokens"] += used.output_tokens
    usage["calls"] += 1
    usage["cost_usd"] = None if cost is None or usage["cost_usd"] is None else round(usage["cost_usd"] + cost, 6)
    out = []
    for p in answer.proposals[:4]:
        kind = CandidateKind(p.kind)
        out.append(Proposal(title=p.title[:160], strategy=p.strategy, kind=kind, sql=state["sql"] if kind == CandidateKind.index else p.sql, ddl=p.ddl if kind != CandidateKind.rewrite else [],
                            hypothesis=p.hypothesis[:900], expected_benefit=p.expected_benefit[:600], risks=[r[:300] for r in p.risks[:6]], origin="llm", priority=1.0))  # fmt: skip
    emit(sid, B, "llm", f"{cfg.model} proposed {len(out)} candidates", f"{used.input_tokens:,} input and {used.output_tokens:,} output tokens", tool="llm.generate", **usage)
    return out, usage


def strategize(state: State) -> State:
    sid = state["investigation_id"]
    update(state, stage="hypotheses")
    checker(sid)()
    cfg, cat, rnd = config(state), _catalog(state), state.get("round", 0) + 1
    usage = state.get("usage") or {}
    if rnd == 1:
        proposals = strategist.propose(state["sql"], cat, Plan.model_validate(state["plan"]), store.strategy_scores(state.get("matches", [])))
        emit(sid, B, "tool", f"Rule engine produced {len(proposals)} proposals", tool="strategist.propose")
    else:
        proposals = [Proposal.model_validate(p) for p in state.get("backlog", [])]
        # Feedback from the audit: an index that cost too much gets a second chance in a cheaper form.
        too_costly = {Rejection.write_regression, Rejection.storage_overhead}
        with session() as s:
            for t in state["tested"]:
                if t["rejection"] in too_costly and (row := s.get(Candidate, t["id"])):
                    p = Proposal(title=row.title, strategy=row.strategy, kind=CandidateKind(row.kind), sql=row.sql, ddl=row.ddl, hypothesis=row.hypothesis, risks=row.risks, priority=2)
                    if slim := strategist.narrower(p):
                        proposals.insert(0, slim)
        known = {(re.sub(r"\s+", " ", t["sql"]), tuple(re.sub(r"INDEX \S+", "", d) for d in t["ddl"])) for t in state["tested"]}
        proposals = [p for p in proposals if (re.sub(r"\s+", " ", p.sql or ""), tuple(re.sub(r"INDEX \S+", "", d) for d in p.ddl)) not in known]
        emit(sid, B, "decision", f"Round {rnd}: {len(proposals)} proposals left", "No candidate passed the audit, so the strategist continues with its feedback")
    chosen = strategist.select(proposals, cfg.budget.max_candidates)
    if state["mode"] == "ai":
        try:
            ai, usage = _llm_proposals(state, cat, chosen)
            chosen = (ai + chosen)[: cfg.budget.max_candidates]
        except LLMError as e:
            emit(sid, B, "warning", "The language model is unavailable, using rule-based proposals only", e.message)
    ids = []
    offset = len(state.get("tested", []))
    with session() as s:
        for i, p in enumerate(chosen):
            row = Candidate(investigation_id=sid, ordinal=offset + i + 1, round=rnd, title=p.title, strategy=p.strategy, kind=p.kind, origin=p.origin, sql=p.sql or state["sql"], ddl=p.ddl,
                            hypothesis=p.hypothesis, expected_benefit=p.expected_benefit, risks=p.risks, dependencies=p.dependencies)  # fmt: skip
            s.add(row)
            s.flush()
            ids.append(row.id)
    for cid, p in zip(ids, chosen, strict=True):
        emit(sid, B, "hypothesis", p.title, p.hypothesis, candidate_id=cid, strategy=p.strategy, origin=p.origin)
    if not chosen:
        emit(sid, B, "decision", "Nothing left to try", "No rule applies to the operations that take the time")
    update(state, usage=usage or None)
    return {"pending": ids, "backlog": [p.model_dump(mode="json") for p in proposals if p not in chosen], "round": rnd, "usage": usage, "tested": state.get("tested", [])}


# Agent C, second half
def _prepare(state: State, cand: Candidate, cat: Catalog) -> float:
    """Clone the template and apply the DDL. Returns the build time."""
    name = cand_db(state, cand.id)
    sandbox.clone(state["template"], name)
    build = 0.0
    if cand.ddl:
        with sandbox.connect(name, state["investigation_id"], 300, read_only=False) as c:
            for ddl in cand.ddl:
                validate_ddl(ddl, set(cat.tables))
                started = time.perf_counter()
                c.execute(ddl)
                build += (time.perf_counter() - started) * 1000
            # Expression indexes carry their own statistics, which only exist after ANALYZE.
            if "expression_index" in cand.strategy or "(" in re.sub(r"^[^(]*\(", "", cand.ddl[-1].split(" INCLUDE ")[0].split(" WHERE ")[0], count=1):
                for t in new_indexes(cand):
                    c.execute(f'ANALYZE "{t}"')  # type: ignore[arg-type]
    return build


def new_indexes(cand: Candidate) -> dict[str, list[tuple[str, list[str]]]]:
    """table -> [(index name, columns)] for the candidate's DDL."""
    out: dict[str, list[tuple[str, list[str]]]] = {}
    from sqlglot import exp

    for ddl in cand.ddl:
        tree = validate_ddl(ddl)
        if not isinstance(tree, exp.Create):
            continue
        table = tree.find(exp.Table)
        assert table is not None
        name = tree.this.name
        out.setdefault(table.name, []).append((name, list(dict.fromkeys(c.name for c in tree.find_all(exp.Column)))))
    return out


def _finish(state: State, cid: str, audit: Audit, **values: Any) -> dict[str, Any]:
    sid = state["investigation_id"]
    status = "accepted" if audit.accepted else "rejected"
    with session() as s:
        row = s.get(Candidate, cid)
        assert row is not None
        for k, v in values.items():
            setattr(row, k, v)
        row.status, row.rejection, row.reason, row.checks = status, audit.rejection, audit.reason, audit.checks
        summary = {"id": cid, "title": row.title, "strategy": row.strategy, "kind": row.kind, "sql": row.sql, "ddl": row.ddl, "status": status, "rejection": audit.rejection and str(audit.rejection),
                   "reason": audit.reason, "speedup": row.speedup}  # fmt: skip
    emit(sid, D, "verdict", f"{'Accepted' if audit.accepted else 'Rejected'}: {summary['title']}", audit.reason, candidate_id=cid, accepted=audit.accepted, rejection=summary["rejection"], speedup=summary["speedup"])
    return summary


def experiment(state: State) -> State:
    sid = state["investigation_id"]
    update(state, stage="experiments")
    check, cfg, cat = checker(sid), config(state), _catalog(state)
    check()
    cid, rest = state["pending"][0], state["pending"][1:]
    with session() as s:
        cand = s.get(Candidate, cid)
        assert cand is not None
    emit(sid, C, "experiment", f"Testing: {cand.title}", None, candidate_id=cid)
    failed: Audit | None = None
    limit = min(cfg.budget.statement_timeout_s, max(5.0, 3 * state["baseline"]["median_ms"] / 1000))
    try:
        validate_select(cand.sql)
        with sandbox.measuring():
            build = _prepare(state, cand, cat)
            with sandbox.connect(ensure_base(state), sid, cfg.budget.statement_timeout_s) as b, sandbox.connect(cand_db(state, cid), sid, limit) as c:
                m = measure.compare(b, state["sql"], c, cand.sql, cfg.budget, check,
                                    lambda i, n, x, y: tick(sid, candidate_id=cid, run=i, of=n, baseline_ms=round(x, 3), candidate_ms=round(y, 3)))  # fmt: skip
                plan = measure.explain_plan(c, cand.sql)
        with session() as s:
            row = s.get(Candidate, cid)
            assert row is not None
            row.measurement, row.plan, row.speedup, row.storage = m.model_dump(mode="json"), plan.model_dump(mode="json"), m.speedup, {"build_ms": build}
        emit(sid, C, "measurement", f"{m.speedup:.2f}x: {m.baseline.median_ms:,.2f} ms to {m.candidate.median_ms:,.2f} ms", f"{len(m.candidate.runs_ms)} paired runs, 95% CI {m.ci_low:.2f}x to {m.ci_high:.2f}x",
             candidate_id=cid, tool="measure.compare", speedup=m.speedup)  # fmt: skip
    except UnsafeSQL as e:
        failed = Audit(accepted=False, rejection=Rejection.unsafe_sql, reason=e.message, checks=[{"name": "sql_safety", "passed": False, "observed": e.message, "limit": "allowlisted"}])
    except ExperimentTimeout:
        check()
        failed = Audit(accepted=False, rejection=Rejection.timeout, reason=f"Did not finish within {limit:.1f} s, the original takes {state['baseline']['median_ms'] / 1000:.2f} s",
                       checks=[{"name": "latency", "passed": False, "observed": "timeout", "limit": f"{limit:.1f} s"}])  # fmt: skip
    except psycopg.Error as e:
        check()
        msg = str(e).splitlines()[0]
        failed = Audit(accepted=False, rejection=Rejection.execution_error, reason=f"PostgreSQL refused it: {msg}", checks=[{"name": "execution", "passed": False, "observed": msg, "limit": "runs"}])
    if failed:
        summary = _finish(state, cid, failed)
        sandbox.drop(cand_db(state, cid))
        return {"pending": rest, "current": None, "tested": [*state["tested"], summary]}
    return {"pending": rest, "current": cid}


# Agent D
def audit(state: State) -> State:
    sid, cid = state["investigation_id"], state["current"]
    assert cid is not None
    update(state, stage="validation")
    check, cfg, cat = checker(sid), config(state), _catalog(state)
    check()
    with session() as s:
        cand = s.get(Candidate, cid)
        assert cand is not None and cand.measurement is not None
    name, kind = cand_db(state, cid), CandidateKind(cand.kind)
    m = Measurement.model_validate(cand.measurement)
    build = (cand.storage or {}).get("build_ms", 0.0)
    impact = stored = eq = None
    with sandbox.measuring():
        if not sandbox.exists(name):  # resumed from a checkpoint after a crash
            build = _prepare(state, cand, cat)
        added = new_indexes(cand)
        with sandbox.connect(name, sid, max(cfg.budget.statement_timeout_s, 60), read_only=False) as c:
            if added:
                stored = writes.storage(c, added, build)
                impact = writes.impact(c, cat, added, check)
                emit(sid, D, "check", f"Write cost {impact.worst_regression_pct:+.0f}%, storage {stored.index_bytes / 1048576:.1f} MB",
                     "; ".join(f"{o.op} {o.regression_pct:+.0f}%" for o in impact.ops), candidate_id=cid, tool="writes.impact")  # fmt: skip
            # Speeds up verification only. All timing is done, and indexes cannot change results.
            for t in base_tables(validate_select(state["sql"])):
                for fk in cat.tables[t].foreign_keys if t in cat.tables else []:
                    if not cat.tables[t].has_index_prefix(fk.columns):
                        c.execute(f'CREATE INDEX ON "{t}" ({", ".join(fk.columns)})')  # type: ignore[arg-type]
            try:
                eq = compare(c, state["sql"], cand.sql)
                emit(sid, D, "check", f"Results {eq.verdict}", eq.reason or f"{eq.orig_rows:,} rows compared as multisets, ordering {eq.ordering.replace('_', ' ')}", candidate_id=cid, tool="equivalence.compare")
                if eq.verdict == "equivalent" and kind != CandidateKind.index:
                    eq.probes = Prober(c, cat, state["sql"], cand.sql, check).run()
                    bad = next((p for p in eq.probes if not p.passed), None)
                    emit(sid, D, "check", f"Probe {bad.name} broke the equivalence" if bad and not bad.error else f"Probe {bad.name} was inconclusive" if bad else f"{len(eq.probes)} adversarial probes passed",
                         ", ".join(p.name for p in eq.probes), candidate_id=cid, tool="probes.run")  # fmt: skip
            except psycopg.errors.QueryCanceled:
                check()
                emit(sid, D, "check", "Result comparison timed out", candidate_id=cid)
    verdict = policy.decide(kind, cfg.thresholds, eq, m, impact, stored)
    summary = _finish(state, cid, verdict, equivalence=eq.model_dump(mode="json") if eq else None, writes=impact.model_dump(mode="json") if impact else None,
                      storage=stored.model_dump(mode="json") if stored else None)  # fmt: skip
    sandbox.drop(name)
    return {"current": None, "tested": [*state["tested"], summary]}


# Agent F
def score(speedup_low: float, write_pct: float, storage_pct: float, rewrite: bool) -> float:
    """Ranking score. Gains count on a log scale and from the pessimistic end of the interval, so that going
    from 50x to 55x cannot outweigh a real cost."""
    return round(math.log2(max(speedup_low, 1.0)) - 0.8 * max(write_pct, 0) / 100 - 0.5 * storage_pct / 100 - (0.15 if rewrite else 0), 4)


def scripts(original: str, cand: Candidate) -> tuple[str, str]:
    up, down = [], []
    if cand.ddl:
        up.append("-- Run outside a transaction block. CONCURRENTLY avoids blocking writes while the index builds.\nSET lock_timeout = '5s';")
        down.append("SET lock_timeout = '5s';")
        for d in cand.ddl:
            up.append(re.sub(r"^CREATE INDEX ", "CREATE INDEX CONCURRENTLY IF NOT EXISTS ", d) + ";")
        for table, idx in new_indexes(cand).items():
            up.append(f"ANALYZE {table};")
            down.extend(f"DROP INDEX CONCURRENTLY IF EXISTS {n};" for n, _ in idx)
    if cand.kind != CandidateKind.index:
        up.append(f"-- Replace the query in the application with:\n{cand.sql.rstrip(';')};")
        down.insert(0, f"-- Restore the original query in the application first:\n{original.strip().rstrip(';')};")
    return "\n\n".join(up), "\n\n".join(down)


def recommend(state: State) -> State:
    sid = state["investigation_id"]
    update(state, stage="recommendation")
    checker(sid)()
    with session() as s:
        rows = [s.get(Candidate, t["id"]) for t in state["tested"]]
        good = []
        for r in rows:
            if r and r.status == "accepted" and r.measurement:
                r.score = score(r.measurement["ci_low"], (r.writes or {}).get("worst_regression_pct", 0), (r.storage or {}).get("overhead_pct", 0), r.kind != "index")
                good.append(r)
        good.sort(key=lambda r: -(r.score or 0))
        for i, r in enumerate(good):
            r.rank = i + 1
    rejected = [t for t in state["tested"] if t["status"] == "rejected"]
    alternatives = [{"id": t["id"], "title": t["title"], "why": t["reason"], "status": t["status"]} for t in rejected]
    if not good:
        rec: dict[str, Any] = {"winner_id": None, "headline": "Keep the query as it is", "alternatives": alternatives, "narrated_by": "rules",
                               "summary": f"{len(rejected)} candidate{'s were' if len(rejected) != 1 else ' was'} tested and none passed every check." if rejected else "No rule found a promising change for this plan."}  # fmt: skip
        emit(sid, F, "decision", rec["headline"], rec["summary"])
    else:
        w = good[0]
        mm: dict[str, Any] = w.measurement or {}
        up, down = scripts(state["sql"], w)
        for r in good[1:]:
            why = f"Verified at {r.speedup:.2f}x, but ranks lower (score {r.score:.2f} against {w.score:.2f}) once write cost and storage are counted"
            alternatives.insert(0, {"id": r.id, "title": r.title, "why": why, "status": "accepted"})
        bits = [f"{w.title} cut the median from {mm['baseline']['median_ms']:,.2f} ms to {mm['candidate']['median_ms']:,.2f} ms, a {w.speedup:.2f}x speedup (95% CI {mm['ci_low']:.2f}x to {mm['ci_high']:.2f}x over {len(mm['candidate']['runs_ms'])} paired runs)."]
        probes = (w.equivalence or {}).get("probes") or []
        bits.append(f"The results matched on all {(w.equivalence or {}).get('orig_rows', 0):,} rows" + (f" and in {len(probes)} adversarial data states." if probes else "."))
        if w.writes:
            bits.append(f"The price is {(w.storage or {}).get('index_bytes', 0) / 1048576:.1f} MB of storage and at most {max(w.writes['worst_regression_pct'], 0):.0f}% slower writes.")
        if len(good) > 1:
            bits.append(f"{len(good) - 1} other candidate{'s' if len(good) > 2 else ''} also passed but scored lower.")
        if rejected:
            bits.append(f"{len(rejected)} {'were' if len(rejected) != 1 else 'was'} rejected.")
        rec = {"winner_id": w.id, "headline": w.title, "summary": " ".join(bits), "implementation": up, "rollback": down, "alternatives": alternatives, "speedup": w.speedup, "narrated_by": "rules"}
        if state["mode"] == "ai":
            rec = _narrate(state, rec)
        emit(sid, F, "decision", f"Recommended: {w.title}", rec["summary"], candidate_id=w.id, speedup=w.speedup)
    update(state, recommendation=rec)
    return {"recommendation": rec}


def _narrate(state: State, rec: dict[str, Any]) -> dict[str, Any]:
    cfg = settings_store.load().llm
    facts = {"summary": rec["summary"], "alternatives": rec["alternatives"]}
    try:
        answer, used = providers.create(cfg).generate(prompts.NARRATOR, prompts.data_block(facts), prompts.Narrative)
    except LLMError:
        return rec
    usage = dict(state.get("usage") or {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "calls": 0})
    cost = providers.cost_usd(cfg, used)
    usage |= {"input_tokens": usage["input_tokens"] + used.input_tokens, "output_tokens": usage["output_tokens"] + used.output_tokens, "calls": usage["calls"] + 1,
              "cost_usd": None if cost is None or usage["cost_usd"] is None else round(usage["cost_usd"] + cost, 6)}  # fmt: skip
    update(state, usage=usage)
    if not prompts.grounded(answer.summary, str(facts)):
        emit(state["investigation_id"], F, "warning", "Discarded the model's summary", "It contained a number that was not measured")
        return rec
    return {**rec, "summary": answer.summary, "narrated_by": cfg.model}


# Agent E, storage
def remember(state: State) -> State:
    sid = state["investigation_id"]
    cat, plan = _catalog(state), Plan.model_validate(state["plan"])
    findings = [Finding.model_validate(f) for f in state["findings"]]
    norm, fp = normalise(state["sql"]), fingerprint(state["sql"])
    tables = [t for t in base_tables(validate_select(state["sql"])) if t in cat.tables]
    with session() as s:
        s.query(Memory).filter_by(investigation_id=sid).delete()  # makes a retried run idempotent
        for t in state["tested"]:
            lesson = f"{t['title']}: {t['reason']}"
            s.add(Memory(investigation_id=sid, candidate_id=t["id"], embedding=embed(state["sql"], cat, plan, findings, t["strategy"]), normalized_sql=norm, fingerprint=fp, schema_fingerprint=cat.fingerprint,
                         tables=tables, bottlenecks=sorted({f.code for f in findings}), strategy=t["strategy"], outcome=t["status"], rejection=t["rejection"], speedup=t["speedup"], lesson=lesson))  # fmt: skip
    emit(sid, E, "memory", f"Stored {len(state['tested'])} experiments", "Successes and failures, with their evidence", tool="memory.store")
    return {}


__all__ = ["audit", "establish_baseline", "experiment", "investigate", "recall", "recommend", "remember", "score", "scripts", "strategize"]
