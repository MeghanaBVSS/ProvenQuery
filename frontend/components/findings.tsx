"use client";

import type { Finding } from "@/lib/api";
import { Badge } from "./ui/primitives";

const TONE = { high: "bad", medium: "warn", low: "neutral" } as const;
export function FindingList({ findings, onPick }: { findings: Finding[]; onPick?: (node: string) => void }) {
  if (!findings.length) return <p className="px-4 py-3 text-ink-3">No bottleneck stands out in this plan.</p>;
  return (
    <ul className="divide-y">
      {findings.map((f, i) => (
        <li key={`${f.code}-${f.node_id}-${i}`} className="px-4 py-2.5">
          <div className="flex items-start justify-between gap-2"><p className="font-medium">{f.title}</p><Badge tone={TONE[f.severity]}>{f.severity}</Badge></div>
          <p className="mt-0.5 text-xs text-ink-2">{f.detail}</p>
          {f.node_id && onPick && <button onClick={() => onPick(f.node_id!)} className="mt-1 text-xs text-accent hover:underline">Show in plan</button>}
        </li>
      ))}
    </ul>
  );
}
