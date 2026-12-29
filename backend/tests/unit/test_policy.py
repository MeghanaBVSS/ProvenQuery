"""The verdict must depend on evidence alone, and missing evidence must never count as a pass."""

from typing import Any

import pytest

from provenquery.agents.nodes import score
from provenquery.domain.models import (
    CandidateKind,
    Equivalence,
    Measurement,
    ProbeResult,
    Rejection,
    Series,
    Storage,
    Thresholds,
    WriteImpact,
    WriteOp,
)
from provenquery.experiments import stats
from provenquery.safety.policy import decide

LIMITS = Thresholds()


def series(ms: float) -> Series:
    return Series(runs_ms=[ms] * 9, median_ms=ms, mean_ms=ms, min_ms=ms, max_ms=ms, stdev_ms=0, planning_median_ms=0.1, hit_blocks=1, read_blocks=0, temp_blocks=0, rows=1)


def timing(speedup: float = 10, low: float | None = None, high: float | None = None, p: float = 0.0001) -> Measurement:
    return Measurement(baseline=series(100), candidate=series(100 / speedup), speedup=speedup, ci_low=low or speedup * 0.9, ci_high=high or speedup * 1.1, p_value=p, warmups=2)


def writes(pct: float) -> WriteImpact:
    return WriteImpact(ops=[WriteOp(table="t", op="insert", rows=1, baseline_ms=1, candidate_ms=1 + pct / 100, regression_pct=pct, baseline_wal_bytes=1, candidate_wal_bytes=1)], worst_regression_pct=pct, runs=5)


def same(**kw: Any) -> Equivalence:
    return Equivalence(verdict="equivalent", method="multiset", orig_rows=1, cand_rows=1, **kw)


PASSED = ProbeResult(name="null_injection", description="", passed=True)
STORED = Storage(index_bytes=1 << 20, table_bytes=1 << 24, overhead_pct=6)


def test_a_large_ratio_of_almost_nothing_is_no_improvement() -> None:
    tiny = timing(2).model_copy(update={"baseline": series(0.004), "candidate": series(0.002)})
    out = decide(CandidateKind.index, LIMITS, same(), tiny, writes(0), STORED)
    assert out.rejection == Rejection.no_improvement and "0.002 ms" in (out.reason or "")


def test_accepts_only_with_complete_evidence() -> None:
    assert decide(CandidateKind.index, LIMITS, same(), timing(), writes(10), STORED).accepted
    assert decide(CandidateKind.rewrite, LIMITS, same(probes=[PASSED]), timing(), None, None).accepted


@pytest.mark.parametrize("kind,eq,m,w,s,why", [
    ("index", None, timing(), writes(0), STORED, Rejection.unverifiable),
    ("index", same(), None, writes(0), STORED, Rejection.execution_error),
    ("index", same(), timing(), None, STORED, Rejection.unverifiable),
    ("index", same(), timing(), writes(0), None, Rejection.unverifiable),
    ("rewrite", same(), timing(), None, None, Rejection.unverifiable),
    ("rewrite", same(probes=[PASSED.model_copy(update={"passed": False, "missing": 3})]), timing(), None, None, Rejection.probe_counterexample),
    ("rewrite", same(probes=[PASSED.model_copy(update={"passed": False, "error": "timeout"})]), timing(), None, None, Rejection.unverifiable),
    ("rewrite", Equivalence(verdict="different", method="multiset", missing_rows=1, reason="1 row missing"), timing(500), None, None, Rejection.incorrect_results),
    ("rewrite", Equivalence(verdict="unverifiable", method="static", reason="random()"), timing(500), None, None, Rejection.unverifiable),
    ("index", same(), timing(1.1), writes(0), STORED, Rejection.no_improvement),
    ("index", same(), timing(1.26, low=1.05, high=1.29, p=0.009), writes(0), STORED, Rejection.no_improvement),
    ("index", same(), timing(3, low=0.8, high=9, p=0.4), writes(0), STORED, Rejection.no_improvement),
    ("index", same(), timing(0.5), writes(0), STORED, Rejection.slower),
    ("index", same(), timing(900), writes(100.1), STORED, Rejection.write_regression),
    ("index", same(), timing(900), writes(0), Storage(index_bytes=1 << 24, table_bytes=1 << 24, overhead_pct=100), Rejection.storage_overhead),
])  # fmt: skip
def test_rejects(kind: str, eq: Any, m: Any, w: Any, s: Any, why: Rejection) -> None:
    out = decide(CandidateKind(kind), LIMITS, eq, m, w, s)
    assert not out.accepted and out.rejection == why, out


def test_wrong_results_outrank_every_other_reason() -> None:
    wrong = Equivalence(verdict="different", method="multiset", missing_rows=1, reason="x")
    out = decide(CandidateKind.combined, LIMITS, wrong, timing(0.5), writes(500), STORED)
    assert out.rejection == Rejection.incorrect_results
    assert sum(not c["passed"] for c in out.checks) >= 3  # the other failures are still listed


def test_limits_are_configurable() -> None:
    strict = Thresholds(max_write_regression_pct=5)
    assert decide(CandidateKind.index, strict, same(), timing(), writes(10), STORED).rejection == Rejection.write_regression


def test_ranking_weighs_cost_against_gain() -> None:
    assert score(50, 0, 0, False) > score(55, 70, 50, False)
    assert score(100, 20, 20, False) > score(5, 0, 0, False)


def test_statistics() -> None:
    assert stats.p95([1.0] * 19) is None
    assert stats.p95([float(i) for i in range(1, 101)]) == pytest.approx(95, abs=1.1)
    fast, slow = [10 + i % 3 for i in range(15)], [100 + i % 5 for i in range(15)]
    low, high = stats.bootstrap_ratio(slow, fast)
    assert 8 < low < high < 11
    assert stats.bootstrap_ratio(slow, fast) == (low, high)  # seeded
    assert stats.mann_whitney_p(slow, fast) < 0.001
    assert stats.mann_whitney_p(slow, list(slow)) > 0.5
