"use client";

import Link from "next/link";
import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { cn, ms, speed } from "@/lib/utils";
import { Tip } from "./ui/primitives";

export const Legend = ({ items }: { items: { name: string; className: string }[] }) => (
  <ul className="flex gap-4 text-xs text-ink-2">{items.map((i) => <li key={i.name} className="flex items-center gap-1.5"><span className={cn("size-2.5 rounded-full", i.className)} />{i.name}</li>)}</ul>
);

export interface Pair { id: string; label: string; before: number; after: number; href?: string }

/** Before and after for each query on one logarithmic axis, because latencies span four orders of magnitude. */
export function LatencyPairs({ rows }: { rows: Pair[] }) {
  const all = rows.flatMap((r) => [r.before, r.after]);
  const lo = Math.floor(Math.log10(Math.max(Math.min(...all), 0.001))), hi = Math.max(Math.ceil(Math.log10(Math.max(...all))), lo + 1);
  const x = (v: number) => (100 * (Math.log10(Math.max(v, 0.001)) - lo)) / (hi - lo);
  const ticks = Array.from({ length: hi - lo + 1 }, (_, i) => 10 ** (lo + i));
  const tick = (v: number) => (v >= 1000 ? `${v / 1000} s` : `${v} ms`);
  return (
    <div>
      <ul className="relative">
        {rows.map((r) => {
          const a = x(r.after), b = x(r.before);
          const inner = (
            <>
              <span className="truncate pr-3">{r.label}</span>
              <span className="relative h-full">
                {ticks.map((t) => <span key={t} className="absolute inset-y-0 w-px bg-line" style={{ left: `${x(t)}%` }} />)}
                <span className="absolute top-1/2 h-0.5 -translate-y-1/2 bg-line-strong" style={{ left: `${Math.min(a, b)}%`, width: `${Math.abs(b - a)}%` }} />
                <span className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-before ring-2 ring-panel" style={{ left: `${b}%` }} />
                <span className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-after ring-2 ring-panel" style={{ left: `${a}%` }} />
              </span>
              <span className="tnum text-right font-mono text-xs">{speed(r.before / r.after)}</span>
            </>
          );
          const cls = "grid h-7 grid-cols-[minmax(0,14rem)_1fr_4rem] items-center rounded-sm px-1";
          return (
            <li key={r.id}>
              <Tip text={<span className="tnum">{r.label}<br />Original {ms(r.before)}, optimized {ms(r.after)}</span>}>
                {r.href ? <Link href={r.href} className={cn(cls, "hover:bg-raised")}>{inner}</Link> : <div className={cls} tabIndex={0}>{inner}</div>}
              </Tip>
            </li>
          );
        })}
      </ul>
      <div className="grid grid-cols-[minmax(0,14rem)_1fr_4rem] px-1 text-[11px] text-ink-3">
        <span className="pt-1">Median latency, log scale</span>
        <span className="relative h-5">{ticks.map((t) => <span key={t} className="tnum absolute top-1 -translate-x-1/2 whitespace-nowrap" style={{ left: `${x(t)}%` }}>{tick(t)}</span>)}</span>
      </div>
    </div>
  );
}

export function HBars({ rows, unit, color = "var(--series-after)", onPick }: { rows: { key: string; label: string; value: number }[]; unit: string; color?: string; onPick?: (key: string) => void }) {
  return (
    <ResponsiveContainer width="100%" height={rows.length * 28 + 8}>
      <BarChart data={rows} layout="vertical" margin={{ left: 0, right: 36, top: 0, bottom: 0 }} barSize={12} accessibilityLayer>
        <XAxis type="number" hide domain={[0, "dataMax"]} />
        <YAxis type="category" dataKey="label" width={168} axisLine={false} tickLine={false} tick={{ fill: "var(--ink-2)", fontSize: 12 }} interval={0} />
        <Tooltip cursor={{ fill: "var(--raised)" }} content={({ active, payload }) => active && payload?.[0] ? <div className="rounded-md border border-line-strong bg-raised px-2.5 py-1.5 text-xs">{payload[0].payload.label}: {payload[0].payload.value} {unit}</div> : null} />
        <Bar dataKey="value" radius={[0, 4, 4, 0]} isAnimationActive={false} onClick={(d) => onPick?.((d as unknown as { key: string }).key)} style={onPick ? { cursor: "pointer" } : undefined}>
          {rows.map((r) => <Cell key={r.key} fill={color} />)}
          <LabelList dataKey="value" position="right" style={{ fill: "var(--ink)", fontSize: 12 }} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Stats({ items }: { items: { label: string; value: React.ReactNode; note?: React.ReactNode }[] }) {
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border bg-line md:grid-cols-[repeat(auto-fit,minmax(9rem,1fr))]">
      {items.map((i) => (
        <div key={i.label} className="flex flex-col bg-panel px-4 py-3">
          <dt className="text-xs text-ink-3">{i.label}</dt>
          <dd className="tnum mt-0.5 text-xl font-semibold tracking-tight">{i.value}</dd>
          {i.note && <dd className="mt-0.5 text-xs text-ink-3">{i.note}</dd>}
        </div>
      ))}
    </dl>
  );
}
