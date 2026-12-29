"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { hrefOf, Outcome } from "@/components/investigations";
import { Page } from "@/components/shell";
import { CopyButton, Sql, SqlDiff } from "@/components/sql";
import { Button } from "@/components/ui/button";
import { Badge, Empty, Failure, Input, Panel, PanelHead, Skeleton } from "@/components/ui/primitives";
import { api, type Investigation, type Summary } from "@/lib/api";
import { ago, cn, label, ms, speed } from "@/lib/utils";

interface Lineage { root_id: string; title: string; versions: Summary[] }

export default function TimeMachine() {
  const [text, setText] = useState("");
  const search = useDeferredValue(text);
  const [root, setRoot] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["history", search], queryFn: () => api<Lineage[]>(`/history${search ? `?q=${encodeURIComponent(search)}` : ""}`), placeholderData: (p) => p });
  const sorted = [...(list.data ?? [])].sort((a, b) => b.versions.length - a.versions.length);
  const at = root ?? sorted[0]?.root_id ?? null;
  const detail = useQuery({ queryKey: ["lineage", at], queryFn: () => api<Investigation[]>(`/history/${at}`), enabled: !!at });
  return (
    <Page wide title="Time Machine" description="Every version of a query, what was tried, what was decided and how to undo it.">
      {list.isError && <Failure error={list.error} retry={() => list.refetch()} />}
      <div className="grid gap-4 xl:grid-cols-[320px_minmax(0,1fr)]">
        <Panel className="self-start">
          <div className="border-b p-2"><Input aria-label="Filter queries" placeholder="Filter queries" value={text} onChange={(e) => setText(e.target.value)} /></div>
          {list.isPending && <Skeleton className="m-3 h-60" />}
          <ul className="max-h-[70vh] overflow-y-auto">{sorted.map((l) => <li key={l.root_id}><button onClick={() => setRoot(l.root_id)} aria-pressed={at === l.root_id} className={cn("flex w-full items-center justify-between gap-2 border-l-2 border-transparent px-3 py-2 text-left hover:bg-raised", at === l.root_id && "border-accent bg-raised")}><span className="min-w-0"><span className="block truncate font-medium">{l.title}</span><span className="text-xs text-ink-3">{l.versions.length} version{l.versions.length > 1 && "s"}, {ago(l.versions[0]!.created_at)}</span></span><span className="tnum font-mono text-xs text-good">{l.versions[0]!.speedup ? speed(l.versions[0]!.speedup) : ""}</span></button></li>)}</ul>
          {list.data?.length === 0 && <Empty title="No history">{text ? "Nothing matches." : "Optimized queries appear here."}</Empty>}
        </Panel>
        <div className="min-w-0">
          {detail.isError && <Failure error={detail.error} />}
          {at && detail.isPending && <Skeleton className="h-96" />}
          <ol className="flex flex-col gap-4">{detail.data?.map((v, i) => <Version key={v.id} v={v} parent={detail.data.find((p) => p.id === v.parent_id)} latest={i === 0} />)}</ol>
        </div>
      </div>
    </Page>
  );
}

function Version({ v, parent, latest }: { v: Investigation; parent?: Investigation; latest: boolean }) {
  const [open, setOpen] = useState(latest);
  const winner = v.items.find((c) => c.id === v.recommendation?.winner_id);
  return (
    <li><Panel>
      <PanelHead title={`Version ${v.version}`} hint={new Date(v.created_at).toLocaleString()}>
        {v.decision && <Badge tone={v.decision === "adopted" ? "good" : "neutral"}>{label(v.decision)}</Badge>}<Outcome i={v} />
        <Button size="sm" variant="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Collapse" : "Expand"}</Button>
      </PanelHead>
      <p className="tnum px-4 py-3 text-ink-2">{v.baseline_ms != null && `Baseline ${ms(v.baseline_ms)}. `}{winner?.measurement ? `${winner.title} brought it to ${ms(winner.measurement.candidate.median_ms)}, ${speed(winner.speedup)} faster.` : v.recommendation?.headline ?? v.error?.message ?? ""} {v.candidates > 0 && `${v.candidates} candidates tested, ${v.rejected} rejected.`}{v.decision_note && ` Note: ${v.decision_note}`}</p>
      {open && <div className="flex flex-col gap-4 border-t p-4">
        {parent && parent.formatted_sql !== v.formatted_sql ? <section><h3 className="mb-2 font-semibold">What changed since version {parent.version}</h3><SqlDiff before={parent.formatted_sql} after={v.formatted_sql} /></section> : <section><h3 className="mb-2 font-semibold">Query</h3><Sql code={v.formatted_sql} /></section>}
        {v.items.length > 0 && <section><h3 className="mb-1 font-semibold">Attempts</h3><ul className="divide-y">{v.items.map((c) => <li key={c.id} className="flex items-center justify-between gap-3 py-1.5"><span className="min-w-0 truncate">{c.title}</span><span className="flex shrink-0 items-center gap-2"><span className="tnum font-mono text-xs text-ink-2">{speed(c.speedup)}</span><Badge tone={c.status === "accepted" ? "good" : c.status === "rejected" ? "bad" : "neutral"}>{c.status === "accepted" ? "Accepted" : label(c.rejection ?? c.status)}</Badge></span></li>)}</ul></section>}
        {v.recommendation?.rollback && <section><div className="mb-2 flex items-center justify-between"><h3 className="font-semibold">Rollback</h3><CopyButton text={v.recommendation.rollback} label="Copy" /></div><Sql code={v.recommendation.rollback} copy={false} /></section>}
        <div className="flex gap-2"><Button asChild size="sm"><Link href={hrefOf(v)}>Open</Link></Button><Button asChild size="sm"><Link href={`/studio?from=${v.id}`}>Start a new version from this one</Link></Button></div>
      </div>}
    </Panel></li>
  );
}
