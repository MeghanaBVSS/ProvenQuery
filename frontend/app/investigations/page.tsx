"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { InvestigationTable } from "@/components/investigations";
import { Page } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Empty, Failure, Input, Panel, Select, Skeleton } from "@/components/ui/primitives";
import { api, type Summary } from "@/lib/api";

export default function InvestigationsPage() {
  const [status, setStatus] = useState("all");
  const [text, setText] = useState("");
  const [size, setSize] = useState(50);
  const q = useQuery({ queryKey: ["investigations", status, size], queryFn: () => api<Summary[]>(`/investigations?limit=${size}${status === "all" ? "" : `&status=${status}`}`), refetchInterval: 4000, placeholderData: (p) => p });
  const rows = q.data?.filter((i) => `${i.title} ${i.sql}`.toLowerCase().includes(text.toLowerCase()));
  return (
    <Page title="Investigations" description="Each run of the optimization workflow, newest first." actions={<Button variant="primary" asChild><Link href="/studio">Optimize a query</Link></Button>}>
      <div className="mb-3 flex gap-2">
        <Input aria-label="Filter by title or SQL" placeholder="Filter by title or SQL" value={text} onChange={(e) => setText(e.target.value)} className="max-w-72" />
        <Select label="Status" value={status} onChange={setStatus} options={[["all", "All statuses"], ["running", "Running"], ["queued", "Queued"], ["completed", "Completed"], ["failed", "Failed"], ["cancelled", "Cancelled"]].map(([value, label]) => ({ value: value!, label: label! }))} />
      </div>
      {q.isError && <Failure error={q.error} retry={() => q.refetch()} />}
      {q.isPending && <Skeleton className="h-96" />}
      {rows && <Panel>{rows.length ? <InvestigationTable rows={rows} /> : <Empty title="Nothing matches">{q.data?.length ? "Try another filter." : "Start with a sample query in Query Studio."}</Empty>}</Panel>}
      {q.data?.length === size && size < 200 && <Button className="mt-3" onClick={() => setSize(Math.min(200, size + 50))}>Show more</Button>}
    </Page>
  );
}
