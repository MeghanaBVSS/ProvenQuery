"use client";

import { Check, X } from "lucide-react";
import type { Candidate, Cell, Check as CheckRow, Equivalence, Measurement, WriteImpact } from "@/lib/api";
import { cn, bytes, int, label, ms, pct, speed } from "@/lib/utils";
import { Badge, Tip, type Tone } from "./ui/primitives";

export const statusTone = (s: string): Tone => (s === "accepted" || s === "completed" || s === "improved" || s === "adopted" ? "good" : s === "rejected" || s === "failed" ? "bad" : s === "running" || s === "queued" ? "accent" : "neutral");

export function Verdict({ c }: { c: Pick<Candidate, "status" | "rejection"> }) {
  if (c.status === "accepted") return <Badge tone="good"><Check />Accepted</Badge>;
  if (c.status === "rejected") return <Badge tone="bad"><X />{label(c.rejection)}</Badge>;
  return <Badge>Waiting</Badge>;
}

/** Every measured run as a dot, medians as ticks, on one shared linear scale from zero. */
export function RunStrip({ before, after, height = 44 }: { before: number[]; after: number[]; height?: number }) {
  const max = Math.max(...before, ...after, 0.001) * 1.04;
  const median = (xs: number[]) => { const s = [...xs].sort((a, b) => a - b); return s.length % 2 ? s[(s.length - 1) / 2]! : (s[s.length / 2 - 1]! + s[s.length / 2]!) / 2; };
  const row = (xs: number[], cls: string, name: string) => (
    <div className="flex items-center gap-2">
      <span className="w-16 shrink-0 text-xs text-ink-3">{name}</span>
      <div className="relative flex-1 border-b" style={{ height: height / 2 }}>
        {xs.map((v, i) => (
          <Tip key={i} text={`${name}, run ${i + 1}: ${ms(v)}`}>
            <span className={cn("absolute top-1/2 size-2 -translate-x-1/2 -translate-y-1/2 rounded-full opacity-60 hover:opacity-100", cls)} style={{ left: `${(100 * v) / max}%` }} />
          </Tip>
        ))}
        {xs.length > 0 && <span className={cn("absolute inset-y-0.5 w-0.5 -translate-x-1/2", cls)} style={{ left: `${(100 * median(xs)) / max}%` }} />}
      </div>
      <span className="tnum w-16 shrink-0 text-right font-mono text-xs">{xs.length ? ms(median(xs)) : "–"}</span>
    </div>
  );
  return <div className="flex flex-col gap-1" role="img" aria-label={`Original median ${before.length ? ms(median(before)) : "unknown"}, candidate median ${after.length ? ms(median(after)) : "unknown"}`}>{row(before, "bg-before", "Original")}{row(after, "bg-after", "Candidate")}</div>;
}

export function MeasurementTable({ m }: { m: Measurement }) {
  const rows: [string, string, string][] = [
    ["Median", ms(m.baseline.median_ms), ms(m.candidate.median_ms)],
    ["p95", m.baseline.p95_ms == null ? "under 20 runs" : ms(m.baseline.p95_ms), m.candidate.p95_ms == null ? "under 20 runs" : ms(m.candidate.p95_ms)],
    ["Fastest / slowest", `${ms(m.baseline.min_ms)} / ${ms(m.baseline.max_ms)}`, `${ms(m.candidate.min_ms)} / ${ms(m.candidate.max_ms)}`],
    ["Planning, median", ms(m.baseline.planning_median_ms), ms(m.candidate.planning_median_ms)],
    ["Buffers hit / read", `${int(m.baseline.hit_blocks)} / ${int(m.baseline.read_blocks)}`, `${int(m.candidate.hit_blocks)} / ${int(m.candidate.read_blocks)}`],
    ["Temp blocks", int(m.baseline.temp_blocks), int(m.candidate.temp_blocks)],
    ["Rows returned", int(m.baseline.rows), int(m.candidate.rows)],
    ["Timed runs", int(m.baseline.runs_ms.length), int(m.candidate.runs_ms.length)],
  ];
  return <Table head={["", "Original", "Candidate"]} rows={rows} numeric={[1, 2]} />;
}

export function Table({ head, rows, numeric = [] }: { head: React.ReactNode[]; rows: React.ReactNode[][]; numeric?: number[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead><tr>{head.map((h, i) => <th key={i} scope="col" className={cn("whitespace-nowrap border-b px-3 py-2 text-left text-xs font-medium text-ink-3", numeric.includes(i) && "text-right")}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i} className="border-b last:border-0">{r.map((c, j) => <td key={j} className={cn("px-3 py-2 align-top", numeric.includes(j) && "tnum whitespace-nowrap text-right font-mono text-xs", j === 0 && "text-ink-2")}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

const CHECKS: Record<string, string> = { result_equivalence: "Same results", adversarial_probes: "Adversarial probes", latency: "Faster", time_saved: "Time saved", write_regression: "Write cost", storage: "Storage", sql_safety: "SQL safety", execution: "Runs" };
export function Checks({ checks }: { checks: CheckRow[] }) {
  return (
    <ul className="divide-y">
      {checks.map((c) => (
        <li key={c.name} className="flex items-start gap-2.5 py-2">
          <span className={cn("mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full", c.passed ? "bg-good-soft text-good" : "bg-bad-soft text-bad")}>{c.passed ? <Check className="size-3" aria-label="Passed" /> : <X className="size-3" aria-label="Failed" />}</span>
          <div className="min-w-0">
            <p className="font-medium">{CHECKS[c.name] ?? label(c.name)}</p>
            <p className="break-words font-mono text-xs text-ink-2">{String(c.observed)} <span className="text-ink-3">limit {c.limit}</span></p>
          </div>
        </li>
      ))}
    </ul>
  );
}

const cell = (v: Cell) => (v === null ? <span className="text-ink-3">NULL</span> : String(v));
function Rows({ title, columns, rows }: { title: string; columns: string[]; rows: Cell[][] }) {
  if (!rows.length) return null;
  return (
    <div className="mt-3">
      <p className="mb-1 text-xs font-medium text-ink-2">{title}</p>
      <div className="overflow-x-auto rounded-md border"><table className="w-full font-mono text-xs">
        <thead><tr className="border-b">{columns.map((c, i) => <th key={i} className="whitespace-nowrap px-2.5 py-1.5 text-left font-medium text-ink-3">{c}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i} className="border-b last:border-0">{r.map((v, j) => <td key={j} className="whitespace-nowrap px-2.5 py-1.5">{cell(v)}</td>)}</tr>)}</tbody>
      </table></div>
    </div>
  );
}

export function EquivalenceView({ e, sameSql }: { e: Equivalence; sameSql: boolean }) {
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={e.verdict === "equivalent" ? "good" : "bad"}>{label(e.verdict)}</Badge>
        <span className="text-ink-2">{e.reason || `${int(e.orig_rows)} rows compared, duplicates and NULLs included. Ordering: ${e.ordering.replace(/_/g, " ")}.`}</span>
      </div>
      {(e.missing_rows > 0 || e.extra_rows > 0) && <p className="mt-2 text-ink-2">The original returns {int(e.orig_rows)} rows and the candidate {int(e.cand_rows)}.</p>}
      <Rows title={`Missing rows (${e.missing_sample.length} of ${int(e.missing_rows)})`} columns={e.columns} rows={e.missing_sample} />
      <Rows title={`Unexpected rows (${e.extra_sample.length} of ${int(e.extra_rows)})`} columns={e.columns} rows={e.extra_sample} />
      {e.probes.length > 0 ? (
        <ul className="mt-4 divide-y border-t">
          {e.probes.map((p) => (
            <li key={p.name} className="grid grid-cols-[auto_1fr_auto] items-start gap-x-2.5 py-2">
              {p.passed ? <Check className="mt-0.5 size-3.5 text-good" aria-label="Passed" /> : <X className="mt-0.5 size-3.5 text-bad" aria-label="Failed" />}
              <div className="min-w-0"><p className="font-medium">{label(p.name)}</p><p className="text-xs text-ink-3">{p.description}. {p.applied.join("; ")}</p></div>
              <span className="tnum text-right font-mono text-xs text-ink-2">{p.error ?? (p.passed ? `${int(p.orig_rows)} rows` : `${int(p.missing)} missing, ${int(p.extra)} extra`)}</span>
            </li>
          ))}
        </ul>
      ) : sameSql && <p className="mt-2 text-xs text-ink-3">Probes are not needed here: the SQL is unchanged, and an index cannot alter results.</p>}
    </div>
  );
}

export function WritesTable({ w }: { w: WriteImpact }) {
  return <Table head={["Statement", "Rows", "Before", "After", "Change", "WAL before", "WAL after"]} numeric={[1, 2, 3, 4, 5, 6]}
    rows={w.ops.map((o) => [`${o.op.toUpperCase()} ${o.table}`, int(o.rows), ms(o.baseline_ms), ms(o.candidate_ms), <span key="c" className={o.regression_pct > 10 ? "text-warn" : undefined}>{pct(o.regression_pct)}</span>, bytes(o.baseline_wal_bytes), bytes(o.candidate_wal_bytes)])} />;
}

export const Speed = ({ v, className }: { v: number | null; className?: string }) => <span className={cn("tnum font-mono", v != null && v < 1 && "text-bad", className)}>{speed(v)}</span>;
