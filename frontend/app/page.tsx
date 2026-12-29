"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { HBars, LatencyPairs, Legend, Stats } from "@/components/charts";
import { InvestigationTable } from "@/components/investigations";
import { Page } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Empty, Failure, Panel, PanelHead, Skeleton } from "@/components/ui/primitives";
import { api, type Overview } from "@/lib/api";
import { label, ms, speed } from "@/lib/utils";

export default function OverviewPage() {
  const q = useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/overview"), refetchInterval: 8000 });
  const router = useRouter();
  const d = q.data;
  const pairs = [...(d?.latency ?? [])].sort((a, b) => b.baseline_ms / b.optimized_ms - a.baseline_ms / a.optimized_ms);
  return (
    <Page title="Overview" description="Every number here comes from executed queries stored in the experiment log." actions={<Button variant="primary" asChild><Link href="/studio">Optimize a query</Link></Button>}>
      {q.isError && <Failure error={q.error} retry={() => q.refetch()} />}
      {q.isPending && <div className="flex flex-col gap-4"><Skeleton className="h-20" /><Skeleton className="h-72" /><Skeleton className="h-60" /></div>}
      {d && d.analyzed === 0 && (
        <Panel><Empty title="No investigations yet" action={<Button variant="primary" asChild><Link href="/studio">Open Query Studio</Link></Button>}>Pick one of the slow sample queries or paste your own. ProvenQuery measures it, tries fixes in a disposable copy of the database and keeps only what it can prove.</Empty></Panel>
      )}
      {d && d.analyzed > 0 && (
        <div className="flex flex-col gap-4">
          <Stats items={[
            { label: "Queries analyzed", value: d.analyzed, note: d.active ? `${d.active} running now` : `${d.candidates} experiments` },
            { label: "Improved", value: d.improved, note: `${Math.round((100 * d.improved) / Math.max(d.analyzed, 1))}% of queries` },
            { label: "Median speedup", value: speed(d.median_speedup), note: "improved queries only" },
            { label: "Time saved", value: ms(d.saved_ms_per_run), note: "running each improved query once" },
            { label: "Harmful changes stopped", value: d.prevented, note: `${(d.prevented_by_reason.incorrect_results ?? 0) + (d.prevented_by_reason.probe_counterexample ?? 0)} would have changed results` },
          ]} />
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
            <Panel>
              <PanelHead title="Latency before and after"><Legend items={[{ name: "Original", className: "bg-before" }, { name: "Optimized", className: "bg-after" }]} /></PanelHead>
              <div className="p-3">{pairs.length ? <LatencyPairs rows={pairs.slice(0, 14).map((p) => ({ id: p.investigation_id, label: p.title, before: p.baseline_ms, after: p.optimized_ms, href: `/investigations/${p.investigation_id}/results` }))} /> : <Empty title="No accepted change yet" />}
                {pairs.length > 14 && <p className="px-1 pt-2 text-xs text-ink-3">The 14 largest of {pairs.length}. <Link className="text-accent hover:underline" href="/investigations">All investigations</Link></p>}
              </div>
            </Panel>
            <Panel>
              <PanelHead title="What makes queries slow" hint="queries affected" />
              <div className="border-b p-3">{d.bottlenecks.length ? <HBars unit="queries" rows={d.bottlenecks.slice(0, 10).map((b) => ({ key: b.code, label: label(b.code), value: b.queries }))} /> : <Empty title="No findings yet" />}</div>
              <PanelHead title="Harmful changes stopped" hint="candidates" />
              <div className="p-3">{d.prevented ? <HBars unit="candidates" color="var(--bad)" onPick={(k) => router.push(`/graveyard?reason=${k}`)} rows={Object.entries(d.prevented_by_reason).sort((a, b) => b[1] - a[1]).map(([key, value]) => ({ key, label: label(key), value }))} /> : <p className="p-1 text-ink-3">None so far.</p>}</div>
            </Panel>
          </div>
          <Panel>
            <PanelHead title="Recent investigations"><Link href="/investigations" className="text-xs text-accent hover:underline">All investigations</Link></PanelHead>
            <InvestigationTable rows={d.recent} />
          </Panel>
        </div>
      )}
    </Page>
  );
}
