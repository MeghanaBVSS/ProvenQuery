"use client";

import { Maximize2, Minus, Plus } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import type { Plan, PlanNode } from "@/lib/api";
import { cn, int, label, ms } from "@/lib/utils";
import { Button } from "./ui/button";
import { Badge } from "./ui/primitives";

const W = 188, H = 88, GX = 18, GY = 40;
interface Placed { node: PlanNode; x: number; y: number; parent?: Placed }

function layout(plan: Plan) {
  const placed: Placed[] = [];
  let leaf = 0, depth = 0;
  const visit = (node: PlanNode, level: number): Placed => {
    depth = Math.max(depth, level);
    const kids = node.children.map((c) => visit(c, level + 1));
    const x = kids.length ? (kids[0]!.x + kids.at(-1)!.x) / 2 : leaf++ * (W + GX);
    const me: Placed = { node, x, y: level * (H + GY) };
    kids.forEach((k) => { k.parent = me; });
    placed.push(me);
    return me;
  };
  visit(plan.root, 0);
  return { placed, width: leaf * (W + GX) - GX, height: (depth + 1) * (H + GY) - GY };
}

const FLAGS: Record<string, string> = {
  selective_seq_scan: "Discards most rows", repeated_seq_scan: "Repeated full scan", cardinality_misestimate: "Wrong estimate", spills_to_disk: "Spills to disk",
  nested_loop_explosion: "Many inner loops", large_sort: "Large sort", index_filter_waste: "Wasted index reads", correlated_subplan: "Runs per row",
};

export function PlanTree({ plan, executed = true, className, highlight }: { plan: Plan; executed?: boolean; className?: string; highlight?: string | null }) {
  const { placed, width, height } = useMemo(() => layout(plan), [plan]);
  const [picked, setPicked] = useState<string | null>(null);
  const [zoom, setZoom] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState(1);
  const measure = (el: HTMLDivElement | null) => {
    box.current = el;
    if (!el) return;
    const ro = new ResizeObserver(() => setFit(Math.min(1, Math.max(0.4, (el.clientWidth - 32) / width), Math.max(0.68, (el.clientHeight - 32) / height))));
    ro.observe(el);
    return () => ro.disconnect();
  };
  const scale = zoom ?? fit;
  const id = picked ?? highlight ?? (executed ? plan.bottleneck_id : null) ?? "0";
  const selected = placed.find((p) => p.node.id === id)?.node ?? plan.root;
  const maxRows = Math.max(...placed.map((p) => (executed ? p.node.actual_rows : p.node.est_rows)), 10);

  return (
    <div className={cn("flex min-h-0 flex-col", className)}>
      <div className="relative min-h-0 flex-1">
        <div ref={measure} className="h-full min-h-56 overflow-auto p-4" tabIndex={0} role="group" aria-label="Execution plan tree">
          <div className="relative mx-auto" style={{ width: width * scale, height: height * scale }}>
            <div className="absolute left-0 top-0 origin-top-left" style={{ width, height, transform: `scale(${scale})` }}>
              <svg className="absolute inset-0" width={width} height={height} aria-hidden>
                {placed.map((p) => p.parent && (
                  <path key={p.node.id} fill="none" stroke="var(--line-strong)" strokeLinecap="round"
                    strokeWidth={1 + 5 * (Math.log10(1 + (executed ? p.node.actual_rows : p.node.est_rows)) / Math.log10(1 + maxRows))}
                    d={`M${p.x + W / 2} ${p.y} C${p.x + W / 2} ${p.y - GY / 2}, ${p.parent.x + W / 2} ${p.parent.y + H + GY / 2}, ${p.parent.x + W / 2} ${p.parent.y + H}`} />
                ))}
              </svg>
              {placed.map((p) => <NodeCard key={p.node.id} p={p} executed={executed} hot={executed && p.node.id === plan.bottleneck_id} selected={p.node.id === selected.id} onSelect={() => setPicked(p.node.id)} />)}
            </div>
          </div>
        </div>
        <div className="absolute right-2 top-2 flex rounded-md border bg-panel">
          <Button variant="ghost" size="icon" aria-label="Zoom out" onClick={() => setZoom(Math.max(0.3, scale - 0.15))}><Minus /></Button>
          <Button variant="ghost" size="icon" aria-label="Zoom in" onClick={() => setZoom(Math.min(1.6, scale + 0.15))}><Plus /></Button>
          <Button variant="ghost" size="icon" aria-label="Fit to width" onClick={() => setZoom(null)}><Maximize2 /></Button>
        </div>
      </div>
      <Detail node={selected} executed={executed} hot={executed && selected.id === plan.bottleneck_id} />
    </div>
  );
}

function NodeCard({ p, executed, hot, selected, onSelect }: { p: Placed; executed: boolean; hot: boolean; selected: boolean; onSelect: () => void }) {
  const n = p.node;
  return (
    <button onClick={onSelect} aria-pressed={selected} data-hot={hot || undefined}
      style={{ left: p.x, top: p.y, width: W, height: H }}
      className={cn("absolute flex flex-col rounded-md border bg-panel px-2.5 py-2 text-left transition-colors hover:border-ink-3", hot && "border-warn bg-warn-soft", selected && "ring-2 ring-accent", n.never_executed && "opacity-55")}>
      <span className="flex items-center justify-between gap-2">
        <span className="truncate text-xs font-semibold">{n.join_type && n.join_type !== "Inner" ? `${n.type} (${n.join_type})` : n.type}</span>
        {executed && <span className="tnum shrink-0 font-mono text-[11px] text-ink-2">{ms(n.self_ms)}</span>}
      </span>
      <span className="truncate font-mono text-[11px] text-ink-3">{n.index ?? n.relation ?? (n.sort_key[0] ? `by ${n.sort_key.join(", ")}` : (n.detail["Subplan Name"] as string) ?? "\u00a0")}</span>
      <span className="mt-auto flex items-center justify-between font-mono text-[11px]">
        <span className="tnum">{executed ? int(n.actual_rows) : `~${int(n.est_rows)}`} <span className="text-ink-3">rows</span></span>
        {hot ? <span className="font-sans font-semibold text-warn">Bottleneck</span> : executed && n.est_error >= 10 ? <span className="text-warn">{n.est_error >= 1000 ? ">999" : Math.round(n.est_error)}x off</span> : null}
      </span>
      {executed && (
        <span className="mt-1 h-1 w-full overflow-hidden rounded-full bg-raised" aria-hidden>
          <span className={cn("block h-full rounded-full", hot ? "bg-warn" : "bg-ink-3")} style={{ width: `${Math.max(n.self_pct, 1)}%` }} />
        </span>
      )}
    </button>
  );
}

function Detail({ node: n, executed, hot }: { node: PlanNode; executed: boolean; hot: boolean }) {
  const facts: [string, string][] = executed
    ? [["Own time", `${ms(n.self_ms)} (${n.self_pct}%)`], ["Rows actual / estimated", `${int(n.actual_rows)} / ${int(n.est_rows)}`], ["Loops", int(n.loops)], ["Buffers hit / read", `${int(n.hit_blocks)} / ${int(n.read_blocks)}`], ...(n.rows_removed ? [["Rows discarded", int(n.rows_removed)] as [string, string]] : []), ...(n.temp_blocks ? [["Temp blocks", int(n.temp_blocks)] as [string, string]] : []), ...(n.workers ? [["Workers", int(n.workers)] as [string, string]] : [])]
    : [["Estimated rows", int(n.est_rows)], ["Cost", n.total_cost.toFixed(0)]];
  const lines = [n.condition, n.filter && `Filter: ${n.filter}`, n.sort_key.length > 0 && `Sort key: ${n.sort_key.join(", ")}`].filter(Boolean);
  return (
    <div className="shrink-0 border-t px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">{n.type}</span>
        {(n.relation || n.index) && <span className="font-mono text-xs text-ink-2">{[n.relation, n.index].filter(Boolean).join(" via ")}</span>}
        {hot && <Badge tone="warn">Bottleneck</Badge>}
        {n.flags.map((f) => <Badge key={f} tone="warn">{FLAGS[f] ?? label(f)}</Badge>)}
        {n.never_executed && <Badge>Never executed</Badge>}
      </div>
      <dl className="mt-1.5 flex flex-wrap gap-x-5 gap-y-0.5 text-xs">
        {facts.map(([k, v]) => <div key={k} className="flex gap-1.5"><dt className="text-ink-3">{k}</dt><dd className="tnum font-mono">{v}</dd></div>)}
      </dl>
      {lines.length > 0 && <p className="mt-1.5 line-clamp-2 break-all font-mono text-[11px] text-ink-2">{lines.join("  ·  ")}</p>}
    </div>
  );
}
