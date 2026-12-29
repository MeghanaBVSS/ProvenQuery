"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Play, Square } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { HBars, LatencyPairs, Legend, Stats } from "@/components/charts";
import { Speed, statusTone, Table } from "@/components/evidence";
import { Page } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Badge, Dialog, Empty, Failure, NumberField, Panel, PanelHead, Select, Skeleton, Tip } from "@/components/ui/primitives";
import { api, isActive, post, type Benchmark, type BenchResult, type Sample } from "@/lib/api";
import { useStream } from "@/lib/use-stream";
import { bytes, int, label, ms, speed } from "@/lib/utils";

export default function BenchmarkLab() {
  const client = useQueryClient();
  const runs = useQuery({ queryKey: ["benchmarks"], queryFn: () => api<Benchmark[]>("/benchmarks"), refetchInterval: 6000 });
  const [pick, setPick] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const id = pick ?? runs.data?.find((r) => isActive(r.status))?.id ?? runs.data?.find((r) => r.status === "completed")?.id ?? runs.data?.[0]?.id ?? null;
  const run = useQuery({ queryKey: ["benchmark", id], queryFn: () => api<Benchmark>(`/benchmarks/${id}`), enabled: !!id, refetchInterval: (s) => (isActive(s.state.data?.status) ? 4000 : false) });
  const b = run.data, active = isActive(b?.status);
  const { events } = useStream(active ? id : null, { onEvent: () => { void client.invalidateQueries({ queryKey: ["benchmark", id] }); } });
  const cancel = useMutation({ mutationFn: () => post(`/benchmarks/${id}/cancel`), onSuccess: () => { toast("Benchmark is stopping"); void run.refetch(); } });
  const now = events.findLast((e) => e.kind === "query");
  return (
    <Page title="Benchmark Lab" description="The full workflow against a fixed set of slow queries, including ones built to trick an optimizer. Nothing is left out of the totals."
      actions={<>
        {runs.data && runs.data.length > 0 && <Select label="Run" value={id ?? ""} onChange={setPick} options={runs.data.map((r) => ({ value: r.id, label: `${new Date(r.created_at).toLocaleString()}, ${r.total} queries, ${r.status}` }))} />}
        {b && !active && b.summary && <Button asChild><a href={`/api/benchmarks/${b.id}/report`} download><Download />Report</a></Button>}
        {active ? <Button variant="danger" onClick={() => cancel.mutate()} disabled={cancel.isPending}><Square />Stop</Button> : <Button variant="primary" onClick={() => setOpen(true)}><Play />Run benchmark</Button>}
      </>}>
      {(runs.error || run.error) && <Failure error={runs.error ?? run.error} retry={() => runs.refetch()} />}
      {(runs.isPending || (id && run.isPending)) && <Skeleton className="h-96" />}
      {runs.data?.length === 0 && <Panel><Empty title="No benchmark yet" action={<Button variant="primary" onClick={() => setOpen(true)}>Run benchmark</Button>}>A full run measures 59 queries and takes several minutes.</Empty></Panel>}
      {b && <div className="flex flex-col gap-4">
        {(active || b.error) && <Panel className="px-4 py-3">
          <div className="flex justify-between gap-3"><p className="min-w-0 truncate">{b.error ? <span className="text-bad">{b.error}</span> : now ? <>Testing <Link className="text-accent hover:underline" href={`/investigations/${now.data?.investigation_id}`}>{now.title}</Link></> : "Waiting for a worker"}</p><span className="tnum shrink-0 font-mono text-xs">{b.done} of {b.total}</span></div>
          <div role="progressbar" aria-label="Benchmark progress" aria-valuenow={b.done} aria-valuemax={b.total} className="mt-2 h-1 overflow-hidden rounded-full bg-raised"><div className="h-full bg-accent transition-[width]" style={{ width: `${(100 * b.done) / Math.max(b.total, 1)}%` }} /></div>
        </Panel>}
        {b.summary && <SummaryView b={b} />}
        {b.results && b.results.length > 0 && <Results rows={b.results} />}
        {b.environment && <Environment b={b} />}
      </div>}
      <Start open={open} setOpen={setOpen} onStarted={(r) => { setPick(r.id); void client.invalidateQueries({ queryKey: ["benchmarks"] }); }} />
    </Page>
  );
}

function SummaryView({ b }: { b: Benchmark }) {
  const s = b.summary!;
  return (
    <>
      <Stats items={[
        { label: "Improved", value: `${s.improved} of ${s.queries}`, note: `${s.unchanged} left unchanged, ${s.failed} failed` },
        { label: "Median speedup, improved", value: speed(s.median_speedup_improved), note: `${speed(s.median_speedup_all)} over all queries` },
        { label: "Candidates accepted", value: `${Math.round(100 * s.acceptance_rate)}%`, note: `${s.accepted} of ${s.candidates}` },
        { label: "Wrong results stopped", value: s.correctness_failures, note: "caught before recommendation" },
        { label: "Too costly for writes", value: s.write_regressions, note: `${s.storage_rejections} more for storage` },
        { label: "Duration", value: `${(s.seconds / 60).toFixed(1)} min`, note: b.mode === "ai" ? `${int(s.input_tokens + s.output_tokens)} tokens, $${s.cost_usd.toFixed(2)}` : "no model calls" },
      ]} />
      <div className="grid gap-4 xl:grid-cols-2">
        <Panel><PanelHead title="Why candidates were rejected" /><div className="p-3"><HBars color="var(--bad)" unit="candidates" rows={Object.entries(s.rejections).sort((a, c) => c[1] - a[1]).map(([key, value]) => ({ key, label: label(key), value }))} /></div></Panel>
        <Panel>
          <PanelHead title="Compared with a one-shot baseline" hint="first rule suggestion, applied without testing" />
          <Table head={["", "ProvenQuery", "One-shot"]} numeric={[1, 2]} rows={[
            ["Median speedup, all queries", speed(s.median_speedup_all), speed(s.naive.median_speedup_all)],
            ["Queries improved within the limits", s.improved, s.naive.outcomes.improved ?? 0],
            ["Changes returning wrong results", `${s.correctness_failures} caught`, `${s.naive.outcomes.incorrect ?? 0} suggested`],
            ["Changes too costly for writes or storage", `${s.write_regressions + s.storage_rejections} caught`, `${s.naive.outcomes.too_costly ?? 0} suggested`],
            ["New index storage", bytes(s.winner_index_bytes), bytes(s.naive.index_bytes)],
          ]} />
          <p className="px-4 py-3 text-xs text-ink-3">All one-shot outcomes: {Object.entries(s.naive.outcomes).map(([k, v]) => `${v} ${label(k).toLowerCase()}`).join(", ")}.</p>
        </Panel>
      </div>
    </>
  );
}

const ORDERS = { suite: "Suite order", speedup: "Largest speedup", slow: "Slowest original" };
function Results({ rows }: { rows: BenchResult[] }) {
  const [filter, setFilter] = useState("all");
  const [order, setOrder] = useState<keyof typeof ORDERS>("suite");
  const [chart, setChart] = useState(false);
  const shown = useMemo(() => {
    const f = rows.filter((r) => filter === "all" || r.outcome === filter || (filter === "trap" && r.trap));
    return order === "suite" ? f : [...f].sort((a, b) => (order === "speedup" ? (b.speedup ?? 0) - (a.speedup ?? 0) : (b.baseline_ms ?? 0) - (a.baseline_ms ?? 0)));
  }, [rows, filter, order]);
  const pairs = shown.filter((r) => r.baseline_ms && r.optimized_ms);
  return (
    <Panel>
      <PanelHead title="Every query" hint={`${shown.length} shown`}>
        {chart && <Legend items={[{ name: "Original", className: "bg-before" }, { name: "Optimized", className: "bg-after" }]} />}
        <Select label="Filter" value={filter} onChange={setFilter} options={[{ value: "all", label: "All outcomes" }, { value: "trap", label: "Traps only" }, ...[...new Set(rows.map((r) => r.outcome))].map((o) => ({ value: o, label: label(o) }))]} />
        <Select label="Order" value={order} onChange={(v) => setOrder(v as keyof typeof ORDERS)} options={Object.entries(ORDERS).map(([value, l]) => ({ value, label: l }))} />
        <Button onClick={() => setChart(!chart)}>{chart ? "Show table" : "Show chart"}</Button>
      </PanelHead>
      {chart ? <div className="p-3">{pairs.length ? <LatencyPairs rows={pairs.map((r) => ({ id: r.query_key, label: r.title, before: r.baseline_ms!, after: r.optimized_ms!, href: r.investigation_id ? `/investigations/${r.investigation_id}/results` : undefined }))} /> : <Empty title="No improved query in this selection" />}</div>
        : <Table head={["Query", "Category", "Outcome", "Original", "Optimized", "Speedup", "Strategy", "One-shot baseline"]} numeric={[3, 4, 5]} rows={shown.map((r) => [
          <span key="t" className="flex items-center gap-2">{r.investigation_id ? <Link href={`/investigations/${r.investigation_id}/results`} className="font-medium text-ink hover:text-accent">{r.title}</Link> : r.title}{r.trap && <Tip text={r.trap}><Badge tone="warn" tabIndex={0}>Trap</Badge></Tip>}</span>,
          label(r.category), <Badge key="o" tone={statusTone(r.outcome)}>{label(r.outcome)}</Badge>, ms(r.baseline_ms), ms(r.optimized_ms), <Speed key="s" v={r.speedup} />, label(r.strategy),
          r.naive ? <span key="n" className={r.naive.outcome === "incorrect" ? "text-bad" : "text-ink-2"}>{label(r.naive.outcome)}{r.naive.speedup != null && `, ${speed(r.naive.speedup)}`}</span> : "–"])} />}
    </Panel>
  );
}

function Environment({ b }: { b: Benchmark }) {
  const e = b.environment!;
  const facts = [["Processor", `${e.cpu}, ${e.cores} cores`], ["Memory", `${e.memory_gb} GB`], ["System", e.os], ["Dataset", `${bytes(e.dataset_bytes)}, seed ${e.seed}`], ["Cache state", e.cache], ["Rows", Object.entries(e.rows).map(([k, v]) => `${k} ${int(v)}`).join(", ")], ["PostgreSQL", Object.entries(e.postgres).map(([k, v]) => `${k} ${v}`).join(", ")]];
  return <Panel><PanelHead title="Environment and method" /><dl className="grid gap-x-6 gap-y-2 px-4 py-3 md:grid-cols-[8rem_1fr]">{facts.map(([k, v]) => <div key={k} className="contents"><dt className="text-ink-3">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>)}</dl></Panel>;
}

function Start({ open, setOpen, onStarted }: { open: boolean; setOpen: (v: boolean) => void; onStarted: (b: Benchmark) => void }) {
  const samples = useQuery({ queryKey: ["samples"], queryFn: () => api<Sample[]>("/samples"), staleTime: Infinity });
  const [scope, setScope] = useState("all");
  const [seconds, setSeconds] = useState(2.5);
  const keys = scope === "all" ? null : (samples.data ?? []).filter((s) => (scope === "trap" ? s.trap : s.category === scope)).map((s) => s.key);
  const start = useMutation({ mutationFn: () => post<Benchmark>("/benchmarks", { keys, measure_seconds: seconds }), onSuccess: (b) => { setOpen(false); onStarted(b); } });
  const count = keys?.length ?? samples.data?.length ?? 0;
  return (
    <Dialog open={open} onOpenChange={setOpen} title="Run benchmark" description="Runs on the demo dataset. Other investigations wait until it is done.">
      <form className="flex flex-col gap-4 p-4" onSubmit={(e) => { e.preventDefault(); start.mutate(); }}>
        <Select label="Queries" value={scope} onChange={setScope} options={[{ value: "all", label: "All queries" }, { value: "trap", label: "Traps only" }, ...[...new Set(samples.data?.map((s) => s.category))].map((c) => ({ value: c, label: label(c) }))]} />
        <NumberField label="Measuring time per candidate" unit="s" min={1} max={30} step={0.5} value={seconds} onChange={setSeconds} hint="Longer gives tighter confidence intervals." />
        <div className="flex items-center justify-between"><span className="text-ink-3">{count} queries</span><Button type="submit" variant="primary" disabled={start.isPending || !count}>Start</Button></div>
      </form>
    </Dialog>
  );
}
