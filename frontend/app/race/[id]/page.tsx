"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { Flag, RotateCcw, Square } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Table } from "@/components/evidence";
import { Page } from "@/components/shell";
import { Sql } from "@/components/sql";
import { Button } from "@/components/ui/button";
import { Badge, Failure, Panel, PanelHead, Skeleton } from "@/components/ui/primitives";
import { api, isActive, post, type Lap, type Race, type Side } from "@/lib/api";
import { useStream } from "@/lib/use-stream";
import { cn, int, ms, speed } from "@/lib/utils";

const NONE: Record<Side, Lap[]> = { original: [], optimized: [] };
const REPLAY_S = 6;

export default function RaceView() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const client = useQueryClient();
  const q = useQuery({ queryKey: ["race", id], queryFn: () => api<Race>(`/races/${id}`), refetchInterval: (s) => (isActive(s.state.data?.status) ? 1500 : false) });
  const [live, setLive] = useState(NONE);
  const [replay, setReplay] = useState<number | null>(null);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  useStream(isActive(q.data?.status) ? id : null, {
    onTick: (t) => { setStartedAt((s) => s ?? Date.now() - Number(t.at)); setLive((s) => { const side = t.side as Side; return s[side].some((l) => l.lap === Number(t.lap)) ? s : { ...s, [side]: [...s[side], { lap: Number(t.lap), ms: Number(t.ms), at: Number(t.at), rows: Number(t.rows), buffers: Number(t.buffers) }] }; }); },
    onEvent: (e) => { if (e.kind === "start") setStartedAt(Math.min(Date.now(), Date.parse(e.ts))); if (e.kind === "lane") setLive((s) => ({ ...s, [e.data!.side as Side]: e.data!.laps as Lap[] })); void client.invalidateQueries({ queryKey: ["race", id] }); },
  });
  const cancel = useMutation({ mutationFn: () => post(`/races/${id}/cancel`), onSuccess: () => q.refetch() });
  const again = useMutation({ mutationFn: () => post<Race>(`/investigations/${q.data!.investigation_id}/race`, { candidate_id: q.data!.candidate_id }), onSuccess: (r) => router.push(`/race/${r.id}`) });
  const r = q.data;
  const longest = r?.result ? Math.max(r.result.total_ms.original, r.result.total_ms.optimized) : 0;
  const clock = useReplay(replay, longest, () => setReplay(null));

  if (q.isError) return <div className="p-6"><Failure error={q.error} retry={() => q.refetch()} /></div>;
  if (!r) return <Skeleton className="m-6 h-96" />;
  const res = r.result;
  const stored = res?.laps ?? live;
  const laps = clock == null ? stored : { original: stored.original.filter((l) => l.at <= clock), optimized: stored.optimized.filter((l) => l.at <= clock) };
  const active = isActive(r.status), over = !!res && clock == null;
  const factor = longest / (REPLAY_S * 1000);

  return (
    <Page wide title={r.title ?? "Query race"} description={<>Same moment, separate database copies, {r.laps ? `${r.laps} laps each` : "same number of laps"}. <Link className="text-accent hover:underline" href={`/investigations/${r.investigation_id}/results`}>Full evidence</Link></>}
      actions={<>
        {active && <Button variant="danger" onClick={() => cancel.mutate()} disabled={cancel.isPending}><Square />Stop</Button>}
        {res && <Button onClick={() => setReplay(performance.now())} disabled={clock != null}><RotateCcw />Replay</Button>}
        {!active && <Button variant="primary" onClick={() => again.mutate()} disabled={again.isPending}><Flag />Race again</Button>}
      </>}>
      {r.error && <Failure error={new Error(r.error)} />}
      <Panel>
        <div className="flex h-11 items-center gap-3 border-b px-4">
          {clock != null ? <Badge tone="warn">Replay</Badge> : active ? <Badge tone="accent">{r.status === "queued" ? "Queued" : "Live"}</Badge> : <Badge>{r.status === "completed" ? "Finished" : "Stopped"}</Badge>}
          <span className="text-xs text-ink-3" aria-live="polite">{clock != null ? `Stored laps from the finished race, played ${factor >= 1 ? `${factor.toFixed(1)}x faster than` : `${(1 / factor).toFixed(1)}x slower than`} real time` : r.status === "queued" ? "Starts when the running experiment has finished." : active ? "Each block is one completed execution. Nothing is interpolated." : "Every block is one real execution."}</span>
          <Clock startedAt={active ? startedAt : null} value={clock ?? (res ? longest : null)} />
        </div>
        <div className="flex flex-col gap-6 px-4 py-6">
          <Lane name="Original" laps={laps.original} of={r.laps} color="bg-before" running={active || clock != null} won={over && res.winner === "original"} share={over ? res.total_ms.original / longest : null} />
          <Lane name="Optimized" laps={laps.optimized} of={r.laps} color="bg-after" running={active || clock != null} won={over && res.winner === "optimized"} share={over ? res.total_ms.optimized / longest : null} />
          {over && <p className="-mt-3 text-xs text-ink-3">The thin bars show the total time of each side on one scale.</p>}
        </div>
        {over && (
          <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="border-t px-4 py-4">
            <p className="text-2xl font-semibold tracking-tight"><span className={res.winner === "optimized" ? "text-good" : "text-bad"}>{speed(res.speedup)}</span> {res.winner === "optimized" ? "faster in this race" : "so the original won this race"}</p>
            <p className="mt-1 max-w-3xl text-ink-2">Both queries compete for the same processor here, so treat this as a demonstration. The verified figure is {speed(res.verified.speedup)}, measured one at a time: {ms(res.verified.baseline_ms)} against {ms(res.verified.candidate_ms)}.</p>
          </motion.div>
        )}
      </Panel>
      {over && <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <Panel className="xl:col-span-2"><PanelHead title="Laps" /><Table head={["Lap", "Original", "Buffers", "Optimized", "Buffers"]} numeric={[1, 2, 3, 4]} rows={Array.from({ length: r.laps }, (_, i) => [i + 1, ms(res.laps.original[i]?.ms), int(res.laps.original[i]?.buffers), ms(res.laps.optimized[i]?.ms), int(res.laps.optimized[i]?.buffers)])} /></Panel>
        <Panel><PanelHead title="Original SQL" /><div className="p-3"><Sql code={res.sql.original} /></div></Panel>
        <Panel><PanelHead title="Optimized SQL" hint={res.sql.original === res.sql.optimized ? "same text, runs with the new index" : undefined} /><div className="p-3"><Sql code={res.sql.optimized} /></div></Panel>
      </div>}
    </Page>
  );
}

function useReplay(start: number | null, total: number, done: () => void) {
  const [at, setAt] = useState(0);
  const finish = useRef(done);
  useEffect(() => { finish.current = done; });
  useEffect(() => {
    if (start == null) return;
    let frame = 0;
    const step = (now: number) => { const t = Math.max(0, now - start) / (REPLAY_S * 1000); setAt(t * total); if (t < 1) frame = requestAnimationFrame(step); else finish.current(); };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [start, total]);
  return start == null ? null : at;
}

function Clock({ startedAt, value }: { startedAt: number | null; value: number | null }) {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => { if (startedAt == null) return; const t = setInterval(() => setNow(Date.now()), 50); return () => clearInterval(t); }, [startedAt]);
  const v = startedAt != null ? Math.max(0, (now ?? startedAt) - startedAt) : value;
  return <span className="tnum ml-auto font-mono text-sm">{v == null ? "0.00 s" : v < 1000 && startedAt == null ? ms(v) : `${(v / 1000).toFixed(2)} s`}</span>;
}

function Lane({ name, laps, of, color, running, won, share }: { name: string; laps: Lap[]; of: number; color: string; running: boolean; won: boolean; share: number | null }) {
  const last = laps.at(-1), count = last?.lap ?? 0, done = count === of;
  return (
    <div role="group" aria-label={`${name}: ${count} of ${of} laps`}>
      <div className="mb-2 flex items-baseline justify-between gap-3"><p className="flex items-center gap-2 text-sm font-semibold">{name}{won && <Badge tone="good">Winner</Badge>}</p><p className="tnum font-mono text-xs text-ink-2">{last ? `${count}${of ? ` of ${of}` : ""}, last lap ${ms(last.ms)}${done ? `, finished at ${ms(last.at)}` : ""}` : of ? `0 of ${of}` : "waiting"}</p></div>
      <div className="grid h-11 gap-0.5" style={{ gridTemplateColumns: `repeat(${of}, minmax(0, 1fr))` }}>
        {Array.from({ length: of }, (_, i) => <div key={i} className="overflow-hidden rounded-sm bg-raised">{i < count ? <motion.div className={cn("h-full", color)} initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} style={{ originX: 0 }} transition={{ duration: 0.12 }} /> : i === count && running ? <div className={cn("h-full animate-pulse opacity-25", color)} /> : null}</div>)}
      </div>
      {share != null && <div className="mt-1.5 h-1.5 rounded-full bg-raised"><div className={cn("h-full min-w-0.5 rounded-full", color)} style={{ width: `${share * 100}%` }} /></div>}
    </div>
  );
}
