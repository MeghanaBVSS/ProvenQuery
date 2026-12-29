"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Speed, Table } from "@/components/evidence";
import { Page } from "@/components/shell";
import { SqlEditor } from "@/components/sql";
import { Button } from "@/components/ui/button";
import { Badge, Empty, Failure, Panel, PanelHead, Select, Skeleton } from "@/components/ui/primitives";
import { api, post, type Memory, type Sample, type Strategy } from "@/lib/api";
import { ago, label, speed } from "@/lib/utils";

export default function MemoryPage() {
  const [strategy, setStrategy] = useState("all");
  const [outcome, setOutcome] = useState("all");
  const [sql, setSql] = useState("SELECT id, status, created_at\nFROM orders\nWHERE customer_id = 42");
  const stats = useQuery({ queryKey: ["memory", "strategies"], queryFn: () => api<Strategy[]>("/memory/strategies") });
  const samples = useQuery({ queryKey: ["samples"], queryFn: () => api<Sample[]>("/samples"), staleTime: Infinity });
  const list = useQuery({ queryKey: ["memory", strategy, outcome], queryFn: () => api<Memory[]>(`/memory?limit=100${strategy === "all" ? "" : `&strategy=${encodeURIComponent(strategy)}`}${outcome === "all" ? "" : `&outcome=${outcome}`}`), placeholderData: (p) => p });
  const search = useMutation({ mutationFn: () => post<Memory[]>("/memory/search", { connection_id: "demo", sql }), onError: () => {} });
  return (
    <Page title="Optimization Memory" description="What worked and what failed on similar queries. Memory changes the order in which ideas are tested, never the verdict.">
      <div className="grid gap-4 xl:grid-cols-2">
        <Panel>
          <PanelHead title="Strategies" hint="success rate over all experiments" />
          {stats.isError && <div className="p-3"><Failure error={stats.error} /></div>}
          {stats.isPending ? <Skeleton className="m-4 h-60" /> : stats.data?.length ? <div className="max-h-[420px] overflow-y-auto"><Table head={["Strategy", "Accepted", "Success", "Median", "Usual failure"]} numeric={[1, 3]} rows={stats.data.map((s) => [
            <button key="n" onClick={() => setStrategy(s.strategy)} className="text-left font-medium text-ink hover:text-accent">{label(s.strategy)}</button>, `${s.accepted} of ${s.tried}`,
            <span key="r" className="flex w-28 items-center gap-2"><span className="h-1.5 flex-1 overflow-hidden rounded-full bg-raised"><span className="block h-full rounded-full bg-good" style={{ width: `${100 * s.success_rate}%` }} /></span><span className="tnum w-8 text-right font-mono text-xs">{Math.round(100 * s.success_rate)}%</span></span>,
            speed(s.median_speedup), s.top_rejection ? <span key="f" className="text-ink-2">{label(s.top_rejection)}</span> : ""])} /></div> : <Empty title="Nothing learned yet">Finished experiments are stored here.</Empty>}
        </Panel>
        <Panel className="flex flex-col">
          <PanelHead title="Find similar experiments" hint="by structure"><Select label="Load a sample" value="" onChange={(k) => setSql(samples.data!.find((s) => s.key === k)!.sql)} options={(samples.data ?? []).map((s) => ({ value: s.key, label: s.title }))} placeholder="Load a sample" className="w-36" /><Button size="sm" variant="primary" onClick={() => search.mutate()} disabled={search.isPending || !sql.trim()}>{search.isPending ? "Searching" : "Search"}</Button></PanelHead>
          <div className="h-36 border-b"><SqlEditor value={sql} onChange={setSql} onRun={() => search.mutate()} /></div>
          <div className="max-h-60 min-h-0 flex-1 overflow-y-auto">
            {search.isError && <div className="p-3"><Failure error={search.error} /></div>}
            {search.data?.length === 0 && <Empty title="No similar experiment" />}
            {!search.data && !search.isError && <p className="p-4 text-ink-3">The query is planned, its shape, tables, predicates and bottlenecks are turned into a vector, and the nearest past experiments are returned.</p>}
            <ul className="divide-y">{search.data?.map((m) => <Item key={m.id} m={m} />)}</ul>
          </div>
        </Panel>
      </div>
      <Panel className="mt-4">
        <PanelHead title="Experiments on record" hint={list.data ? `${list.data.length}${list.data.length === 100 ? " most recent" : ""}` : undefined}>
          <Select label="Strategy" value={strategy} onChange={setStrategy} options={[{ value: "all", label: "All strategies" }, ...(stats.data ?? []).map((s) => ({ value: s.strategy, label: label(s.strategy) }))]} />
          <Select label="Outcome" value={outcome} onChange={setOutcome} options={[{ value: "all", label: "All outcomes" }, { value: "accepted", label: "Accepted" }, { value: "rejected", label: "Rejected" }]} />
        </PanelHead>
        {list.isPending ? <Skeleton className="m-4 h-40" /> : list.data?.length ? <ul className="divide-y">{list.data.map((m) => <Item key={m.id} m={m} />)}</ul> : <Empty title="Nothing matches" />}
      </Panel>
    </Page>
  );
}

function Item({ m }: { m: Memory }) {
  return (
    <li><Link href={`/investigations/${m.investigation_id}/results`} className="grid gap-x-4 px-4 py-2.5 hover:bg-raised md:grid-cols-[minmax(0,1fr)_auto]">
      <div className="min-w-0"><p className="font-medium">{label(m.strategy)} <span className="font-normal text-ink-3">on {m.tables.join(", ")}</span></p><p className="text-ink-2">{m.lesson}</p><p className="mt-0.5 truncate font-mono text-[11px] text-ink-3">{m.normalized_sql}</p></div>
      <div className="flex items-center gap-2 md:flex-col md:items-end"><Badge tone={m.outcome === "accepted" ? "good" : "bad"}>{m.outcome === "accepted" ? "Accepted" : label(m.rejection)}</Badge><span className="text-xs text-ink-3">{m.similarity != null ? `${Math.round(100 * m.similarity)}% similar` : <><Speed v={m.speedup} />, {ago(m.created_at)}</>}</span></div>
    </Link></li>
  );
}
