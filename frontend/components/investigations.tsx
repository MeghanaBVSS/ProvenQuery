"use client";

import Link from "next/link";
import type { Summary } from "@/lib/api";
import { ago, label, ms, speed } from "@/lib/utils";
import { statusTone, Table } from "./evidence";
import { Badge } from "./ui/primitives";

export const hrefOf = (i: Pick<Summary, "id" | "status">) => (i.status === "completed" ? `/investigations/${i.id}/results` : `/investigations/${i.id}`);

export function Outcome({ i }: { i: Summary }) {
  if (i.status === "completed") return i.winner ? <Badge tone="good">{i.winner}</Badge> : <Badge>No safe improvement</Badge>;
  return <Badge tone={statusTone(i.status)}>{i.status === "running" ? label(i.stage) : label(i.status)}</Badge>;
}

export function InvestigationTable({ rows }: { rows: Summary[] }) {
  return (
    <Table head={["Query", "Outcome", "Original", "Speedup", "Tested", "Rejected", "Started"]} numeric={[2, 3, 4, 5]}
      rows={rows.map((i) => [
        <Link key="t" href={hrefOf(i)} className="font-medium text-ink hover:text-accent">{i.title}{i.version > 1 && <span className="font-normal text-ink-3"> v{i.version}</span>}</Link>,
        <Outcome key="o" i={i} />, ms(i.baseline_ms), <span key="s" className={i.speedup ? "text-good" : "text-ink-3"}>{speed(i.speedup)}</span>, i.candidates, i.rejected,
        <span key="a" className="whitespace-nowrap text-ink-3">{ago(i.created_at)}</span>,
      ])} />
  );
}
