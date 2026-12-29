"""The accept or reject decision.

Everything here is a comparison between a measured number and a configured limit. Language models can propose
candidates, but nothing they return reaches this module, so no wording can talk it into accepting one.
"""

from typing import Any

from provenquery.domain.models import (
    Audit,
    CandidateKind,
    Equivalence,
    Measurement,
    Rejection,
    Storage,
    Thresholds,
    WriteImpact,
)

ALPHA = 0.05


def decide(kind: CandidateKind, limits: Thresholds, equivalence: Equivalence | None, measurement: Measurement | None,
           writes: WriteImpact | None, storage: Storage | None) -> Audit:  # fmt: skip
    checks: list[dict[str, Any]] = []
    first: tuple[Rejection, str] | None = None

    def check(name: str, ok: bool, observed: Any, limit: Any, code: Rejection, reason: str) -> None:
        nonlocal first
        checks.append({"name": name, "passed": ok, "observed": observed, "limit": limit})
        if not ok and first is None:
            first = (code, reason)

    if equivalence is None:
        check("result_equivalence", False, "not established", "equivalent", Rejection.unverifiable, "Result equivalence was not established")
    else:
        e = equivalence
        code = Rejection.unverifiable if e.verdict == "unverifiable" else Rejection.schema_mismatch if e.method == "schema" else \
            Rejection.ordering_changed if e.ordering == "different" else Rejection.incorrect_results  # fmt: skip
        check("result_equivalence", e.verdict == "equivalent", e.verdict, "equivalent", code, e.reason)
        wrong = next((p for p in e.probes if not p.passed and not p.error), None)
        stuck = next((p for p in e.probes if p.error), None)
        if wrong:
            check("adversarial_probes", False, wrong.name, "all pass", Rejection.probe_counterexample,
                  f"Counterexample found by {wrong.name}: {wrong.missing:,} rows missing, {wrong.extra:,} unexpected ({'; '.join(wrong.applied[:3])})")  # fmt: skip
        elif stuck:
            check("adversarial_probes", False, stuck.name, "all pass", Rejection.unverifiable, f"Probe {stuck.name} could not confirm equivalence: {stuck.error}")
        elif e.probes:
            check("adversarial_probes", True, f"{len(e.probes)} passed", "all pass", Rejection.probe_counterexample, "")
        elif e.verdict == "equivalent" and kind != CandidateKind.index:
            check("adversarial_probes", False, "none could run", "all pass", Rejection.unverifiable, "No probe could be applied to this schema")

    if measurement is None:
        check("latency", False, "not measured", f">= {limits.min_speedup}x", Rejection.execution_error, "No measurement is available")
    else:
        m = measurement
        slower = m.ci_high < 1
        # The whole interval has to clear the limit. A median alone can clear it by luck when the host is noisy.
        ok = m.speedup >= limits.min_speedup and m.ci_low > 1 and m.ci_low >= limits.min_speedup and m.p_value < ALPHA
        reason = f"Slower than the original: {m.speedup:.2f}x (95% CI {m.ci_low:.2f} to {m.ci_high:.2f})" if slower else \
            f"No sufficient improvement: {m.speedup:.2f}x (95% CI {m.ci_low:.2f} to {m.ci_high:.2f}), at least {limits.min_speedup}x required for the whole interval"  # fmt: skip
        check("latency", ok, f"{m.speedup:.2f}x, CI {m.ci_low:.2f}-{m.ci_high:.2f}, p={m.p_value:.4f}", f"whole CI >= {limits.min_speedup}x, p < {ALPHA}",
              Rejection.slower if slower else Rejection.no_improvement, reason)  # fmt: skip
        saved = m.baseline.median_ms - m.candidate.median_ms
        check("time_saved", saved >= limits.min_saving_ms, f"{saved:.3f} ms per run", f">= {limits.min_saving_ms} ms", Rejection.no_improvement,
              f"Saves only {saved:.3f} ms per run ({m.speedup:.2f}x of {m.baseline.median_ms:.3f} ms), {limits.min_saving_ms} ms required")  # fmt: skip

    if kind != CandidateKind.rewrite:
        if writes is None or not writes.ops:
            check("write_regression", False, "not measured", f"<= {limits.max_write_regression_pct}%", Rejection.unverifiable, "Write cost could not be measured for this table")
        else:
            worst = max(writes.ops, key=lambda o: o.regression_pct)
            check("write_regression", worst.regression_pct <= limits.max_write_regression_pct, f"{worst.regression_pct:+.1f}% ({worst.op} on {worst.table})",
                  f"<= {limits.max_write_regression_pct}%", Rejection.write_regression,
                  f"{worst.op.upper()} on {worst.table} became {worst.regression_pct:.0f}% slower, {limits.max_write_regression_pct:.0f}% allowed")  # fmt: skip
        if storage is None:
            check("storage", False, "not measured", "measured", Rejection.unverifiable, "Index size could not be measured")
        else:
            mb = storage.index_bytes / 1048576
            ok = storage.overhead_pct <= limits.max_storage_overhead_pct and mb <= limits.max_storage_mb
            check("storage", ok, f"{mb:.1f} MB, {storage.overhead_pct:.0f}% of table", f"<= {limits.max_storage_overhead_pct:.0f}% and <= {limits.max_storage_mb:.0f} MB",
                  Rejection.storage_overhead, f"The index needs {mb:.1f} MB, {storage.overhead_pct:.0f}% of its table")  # fmt: skip

    if first:
        return Audit(accepted=False, rejection=first[0], reason=first[1], checks=checks)
    assert measurement is not None
    return Audit(accepted=True, reason=f"All {len(checks)} checks passed with a verified {measurement.speedup:.2f}x median speedup", checks=checks)
