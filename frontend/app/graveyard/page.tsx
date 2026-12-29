"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useDeferredValue, useState } from "react";
import { HBars } from "@/components/charts";
import { Checks, EquivalenceView, MeasurementTable, Speed, Verdict, WritesTable } from "@/components/evidence";
import { Page } from "@/components/shell";
import { Sql, SqlDiff } from "@/components/sql";
import { Dialog, Empty, Failure, Input, Panel, PanelHead, Select, Skeleton } from "@/components/ui/primitives";
import { api, type Grave } from "@/lib/api";
import { ago, bytes, label, pct } from "@/lib/utils";

export default function GraveyardPage() {
  return <Suspense><Graveyard /></Suspense>;
}

function Graveyard() {
  const [reason, setReason] = useState(useSearchParams().get("reason") ?? "all");
  const [text, setText] = useState("");
  const [open, setOpen] = useState<Grave | null>(null);
  const search = useDeferredValue(text);
  const stats = useQuery({ queryKey: ["graveyard", "stats"], queryFn: () => api<Record<string, number>>("/graveyard/stats") });
  const q = useQuery({ queryKey: ["graveyard", reason, search], queryFn: () => api<Grave[]>(`/graveyard?limit=300${reason === "all" ? "" : `&rejection=${reason}`}${search ? `&q=${encodeURIComponent(search)}` : ""}`), placeholderData: (p) => p });
  const total = Object.values(stats.data ?? {}).reduce((a, b) => a + b, 0);
  return (
    <Page title="The Graveyard" description="Optimizations that looked right and failed when tested, with the evidence that ended them.">
      <div className="grid gap-4 xl:grid-cols-[360px_minmax(0,1fr)]">
        <Panel className="self-start">
          <PanelHead title="Cause of death" hint={total ? `${total} rejected` : undefined} />
          <div className="p-3">{stats.isPending ? <Skeleton className="h-40" /> : total ? <HBars color="var(--bad)" unit="rejected" onPick={setReason} rows={Object.entries(stats.data!).map(([key, value]) => ({ key, label: label(key), value }))} /> : <Empty title="Empty so far" />}</div>
        </Panel>
        <div className="min-w-0">
          <div className="mb-3 flex gap-2">
            <Input aria-label="Search" placeholder="Search by query or strategy" value={text} onChange={(e) => setText(e.target.value)} className="max-w-72" />
            <Select label="Reason" value={reason} onChange={setReason} options={[{ value: "all", label: "All reasons" }, ...Object.keys(stats.data ?? {}).map((k) => ({ value: k, label: label(k) }))]} />
          </div>
          {q.isError && <Failure error={q.error} retry={() => q.refetch()} />}
          {q.isPending && <Skeleton className="h-96" />}
          {q.data && <Panel>{q.data.length ? (
            <ul className="divide-y">{q.data.map((g) => (
              <li key={g.id}><button onClick={() => setOpen(g)} className="grid w-full gap-x-4 gap-y-1 px-4 py-3 text-left hover:bg-raised md:grid-cols-[minmax(0,1fr)_auto]">
                <div className="min-w-0"><p className="font-medium">{g.title}</p><p className="truncate text-xs text-ink-3">{g.query_title}, {ago(g.created_at)}</p><p className="mt-1 text-ink-2">{g.reason}</p></div>
                <div className="flex items-center gap-2 md:flex-col md:items-end"><Verdict c={g} /><span className="text-xs text-ink-3">{g.speedup != null && <><Speed v={g.speedup} /> speedup</>}{g.rejection === "write_regression" && g.writes && `, ${pct(g.writes.worst_regression_pct)} writes`}{g.rejection === "storage_overhead" && g.storage?.index_bytes && `, ${bytes(g.storage.index_bytes)}`}</span></div>
              </button></li>
            ))}</ul>
          ) : <Empty title="No rejected optimization matches">{total ? "Try another reason or search." : "Rejected candidates are kept here after the first investigation."}</Empty>}</Panel>}
        </div>
      </div>
      <Dialog open={!!open} onOpenChange={(v) => !v && setOpen(null)} title={open?.title ?? ""} description={open?.query_title} wide>
        {open && <div className="flex flex-col gap-5 p-4">
          <p className="rounded-md bg-bad-soft px-3 py-2 text-bad">{open.reason}</p>
          <section><h3 className="mb-1 font-semibold">Why it seemed right</h3><p className="text-ink-2">{open.hypothesis}</p></section>
          <section><h3 className="mb-1 font-semibold">Attempted change</h3>{open.ddl.length > 0 && <Sql code={open.ddl.join(";\n")} className="mb-2" />}{open.kind !== "index" && <SqlDiff before={open.original_sql} after={open.sql} />}</section>
          {open.checks && open.checks.length > 0 && <section><h3 className="mb-1 font-semibold">Audit</h3><Checks checks={open.checks} /></section>}
          {open.equivalence && (open.equivalence.verdict !== "equivalent" || open.equivalence.probes.some((p) => !p.passed)) && <section><h3 className="mb-2 font-semibold">Result comparison</h3><EquivalenceView e={open.equivalence} sameSql={open.kind === "index"} /></section>}
          {open.writes && <section><h3 className="mb-1 font-semibold">Write cost</h3><WritesTable w={open.writes} /></section>}
          {open.measurement && <section><h3 className="mb-1 font-semibold">Timings</h3><MeasurementTable m={open.measurement} /></section>}
          <Link href={`/investigations/${open.investigation_id}/results`} className="text-accent hover:underline">Open the investigation</Link>
        </div>}
      </Dialog>
    </Page>
  );
}
