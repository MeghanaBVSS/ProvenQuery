"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Flag } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { statusTone, Table } from "@/components/evidence";
import { Page } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Badge, Empty, Failure, Panel, PanelHead, Select, Skeleton } from "@/components/ui/primitives";
import { api, post, type Race, type Summary } from "@/lib/api";
import { ago, label, ms, speed } from "@/lib/utils";

export default function RacePage() {
  const router = useRouter();
  const invs = useQuery({ queryKey: ["investigations", "race"], queryFn: () => api<Summary[]>("/investigations?status=completed&limit=200") });
  const races = useQuery({ queryKey: ["races"], queryFn: () => api<Race[]>("/races"), refetchInterval: 4000 });
  const options = (invs.data ?? []).filter((i) => i.winner);
  const [pick, setPick] = useState("");
  const chosen = pick || options[0]?.id || "";
  const start = useMutation({ mutationFn: () => post<Race>(`/investigations/${chosen}/race`), onSuccess: (r) => router.push(`/race/${r.id}`) });
  return (
    <Page title="Query Race" description="The original and the optimized query run at the same moment, each in its own copy of the database.">
      {(invs.error || races.error) && <Failure error={invs.error ?? races.error} />}
      <Panel className="mb-4">
        {invs.isPending ? <Skeleton className="m-4 h-10" /> : options.length ? (
          <div className="flex flex-wrap items-center gap-2 p-4">
            <Select label="Optimized query" value={chosen} onChange={setPick} className="w-full max-w-lg" options={options.map((i) => ({ value: i.id, label: `${i.title}, ${speed(i.speedup)}, ${ago(i.created_at)}` }))} />
            <Button variant="primary" onClick={() => start.mutate()} disabled={start.isPending || !chosen}><Flag />Start race</Button>
          </div>
        ) : <Empty title="No contestants yet" action={<Button asChild><Link href="/studio">Optimize a query</Link></Button>}>A race needs a query with an accepted optimization.</Empty>}
      </Panel>
      <Panel>
        <PanelHead title="Past races" />
        {races.data?.length ? <Table head={["Query", "Status", "Original", "Optimized", "Race result", "Started"]} numeric={[2, 3, 4]} rows={races.data.map((r) => [<Link key="t" href={`/race/${r.id}`} className="font-medium text-ink hover:text-accent">{r.title}</Link>, <Badge key="s" tone={statusTone(r.status)}>{label(r.status)}</Badge>, ms(r.result?.total_ms.original), ms(r.result?.total_ms.optimized), speed(r.result?.speedup), <span key="a" className="whitespace-nowrap text-ink-3">{ago(r.created_at)}</span>])} /> : races.isPending ? <Skeleton className="m-4 h-24" /> : <Empty title="No races yet" />}
      </Panel>
    </Page>
  );
}
