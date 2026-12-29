"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, Check, CircleSlash, X } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { RunStrip, statusTone, Verdict } from "@/components/evidence";
import { FindingList } from "@/components/findings";
import { PlanTree } from "@/components/plan-tree";
import { Sql } from "@/components/sql";
import { Button } from "@/components/ui/button";
import { Badge, Empty, Failure, Skeleton } from "@/components/ui/primitives";
import { api, isActive, post, type Candidate, type Catalog, type Investigation, type TraceEvent } from "@/lib/api";
import { useStream } from "@/lib/use-stream";
import { bytes, cn, int, label, ms, speed } from "@/lib/utils";

const STAGES = ["investigation", "hypotheses", "experiments", "validation", "recommendation"];
const AGENTS: Record<string, string> = { investigator: "Investigator", strategist: "Strategist", experimenter: "Experiment engineer", auditor: "Safety auditor", memory: "Memory", recommender: "Recommendation", system: "System", user: "You" };
type Live = Record<string, { before: number[]; after: number[]; of: number }>;

export default function Workspace() {
  const { id } = useParams<{ id: string }>();
  const client = useQueryClient();
  const key = ["investigation", id];
  const q = useQuery({ queryKey: key, queryFn: () => api<Investigation>(`/investigations/${id}`), refetchInterval: (s) => (isActive(s.state.data?.status) ? 3000 : false) });
  const [live, setLive] = useState<Live>({});
  const { events, connected } = useStream(id, {
    onEvent: () => { void client.invalidateQueries({ queryKey: key }); },
    onTick: (t) => setLive((s) => {
      const c = String(t.candidate_id), run = Number(t.run);
      const old = run <= 1 ? undefined : s[c];
      return { ...s, [c]: { before: [...(old?.before ?? []), Number(t.baseline_ms)], after: [...(old?.after ?? []), Number(t.candidate_ms)], of: Number(t.of) } };
    }),
  });
  const cancel = useMutation({ mutationFn: () => post(`/investigations/${id}/cancel`), onSuccess: () => { toast("Cancelling. The running statement is stopped first."); void client.invalidateQueries({ queryKey: key }); } });
  const inv = q.data;
  const active = isActive(inv?.status);
  const [picked, setPicked] = useState<string | null>(null);
  const [node, setNode] = useState<string | null>(null);

  const was = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (inv && isActive(was.current) && !isActive(inv.status)) {
      if (inv.status === "completed") toast.success(inv.recommendation?.headline ?? "Investigation completed"); else if (inv.status === "failed") toast.error(inv.error?.message ?? "Investigation failed");
      void client.invalidateQueries({ queryKey: ["investigations"] });
    }
    was.current = inv?.status;
  }, [inv, client]);

  const testing = active ? events.findLast((e) => e.kind === "experiment")?.data?.candidate_id as string | undefined : undefined;
  const done = new Set(events.filter((e) => e.kind === "verdict").map((e) => e.data?.candidate_id));
  const current = testing && !done.has(testing) ? testing : null;

  if (q.isError) return <div className="p-6"><Failure error={q.error} retry={() => q.refetch()} /></div>;
  if (!inv) return <Skeleton className="m-6 h-[80vh]" />;
  const shown = inv.items.find((c) => c.id === picked);
  const plan = shown?.plan ?? (picked ? null : inv.plan);

  return (
    <div className="flex min-h-full flex-col xl:h-dvh xl:min-h-0">
      <header className="border-b bg-panel px-4 pt-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="min-w-0 truncate text-sm font-semibold">{inv.title}</h1>
          {inv.version > 1 && <span className="text-ink-3">v{inv.version}</span>}
          <Badge tone={statusTone(inv.status)}>{label(inv.status)}</Badge>
          <Badge tone={inv.mode === "ai" ? "accent" : "neutral"}>{inv.mode === "ai" ? "AI mode" : "Deterministic mode"}</Badge>
          {active && !connected && <Badge tone="warn">Reconnecting</Badge>}
          <div className="ml-auto flex items-center gap-2">
            <Elapsed inv={inv} />
            {active && <Button size="sm" variant="danger" onClick={() => cancel.mutate()} disabled={inv.status === "cancelling" || cancel.isPending}><CircleSlash />{inv.status === "cancelling" ? "Cancelling" : "Cancel"}</Button>}
            {inv.status === "completed" && <Button size="sm" variant="primary" asChild><Link href={`/investigations/${id}/results`}>View results<ArrowRight /></Link></Button>}
            {(inv.status === "failed" || inv.status === "cancelled") && <Button size="sm" asChild><Link href={`/studio?from=${id}`}>Run again</Link></Button>}
          </div>
        </div>
        <Pipeline inv={inv} events={events} />
      </header>
      {inv.error && <div className="p-3"><Failure error={new Error(inv.error.message)} /></div>}
      <div className="grid min-h-0 flex-1 xl:grid-cols-[300px_minmax(0,1fr)_340px]">
        <Left inv={inv} onNode={(n) => { setPicked(null); setNode(n); }} />
        <section className="flex min-h-0 min-w-0 flex-col border-y xl:border-x xl:border-y-0" aria-label="Plan and experiments">
          <div className="flex h-10 shrink-0 items-center gap-3 border-b px-4">
            <h2 className="font-semibold">{shown ? "Candidate plan" : "Original plan"}</h2>
            <span className="tnum truncate text-xs text-ink-3">{shown ? shown.title : inv.plan ? `${ms(inv.plan.execution_ms)}, ${int(inv.plan.hit_blocks + inv.plan.read_blocks)} buffers` : ""}</span>
            {picked && <Button size="sm" variant="ghost" className="ml-auto" onClick={() => setPicked(null)}>Back to original</Button>}
          </div>
          <div className="h-[380px] min-h-0 xl:h-auto xl:flex-[1.15]">
            {plan ? <PlanTree key={`${picked}-${node}`} plan={plan} highlight={picked ? null : node} className="h-full" /> : picked ? <Empty title="No plan captured">This candidate was rejected before it could be executed.</Empty> : active ? <PlanWait /> : <Empty title="No plan was captured" />}
          </div>
          <div className="flex h-9 shrink-0 items-center gap-3 border-y px-4">
            <h2 className="font-semibold">Experiments</h2>
            <span className="tnum text-xs text-ink-3">{inv.items.length ? `${inv.items.filter((c) => c.status === "accepted").length} accepted, ${inv.items.filter((c) => c.status === "rejected").length} rejected, ${inv.items.filter((c) => c.status === "proposed").length} waiting` : ""}</span>
          </div>
          <ul className="min-h-0 flex-1 divide-y overflow-y-auto">
            {inv.items.map((c) => <Experiment key={c.id} c={c} live={live[c.id]} testing={current === c.id} winner={inv.recommendation?.winner_id === c.id} picked={picked === c.id} onPick={() => setPicked(picked === c.id ? null : c.id)} baseline={inv.baseline?.median_ms ?? null} />)}
            {!inv.items.length && <li><Empty title={active ? "Waiting for hypotheses" : "Nothing to test"}>{active ? "Candidates appear here once the baseline is measured." : inv.status === "completed" ? "No rule or model proposal applied to this query." : "The run ended before any candidate was tested."}</Empty></li>}
          </ul>
        </section>
        <Trace events={events} active={active} onCandidate={setPicked} />
      </div>
    </div>
  );
}

function Elapsed({ inv }: { inv: Investigation }) {
  const [now, setNow] = useState(() => Date.now());
  const active = isActive(inv.status);
  useEffect(() => { if (!active) return; const t = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(t); }, [active]);
  if (!inv.started_at) return null;
  const s = ((inv.finished_at ? Date.parse(inv.finished_at) : now) - Date.parse(inv.started_at)) / 1000;
  return <span className="tnum font-mono text-xs text-ink-3">{Math.max(0, s).toFixed(inv.finished_at ? 1 : 0)} s</span>;
}

function Pipeline({ inv, events }: { inv: Investigation; events: TraceEvent[] }) {
  const at = inv.stage === "done" ? STAGES.length : STAGES.indexOf(inv.stage);
  const tested = inv.items.filter((c) => c.status !== "proposed").length;
  const notes: Record<string, string> = {
    investigation: inv.findings ? `${inv.findings.length} finding${inv.findings.length === 1 ? "" : "s"}` : "", hypotheses: inv.items.length ? `${inv.items.length} candidates` : "", experiments: inv.items.length ? `${tested} of ${inv.items.length} tested` : "",
    validation: events.some((e) => e.kind === "check") ? `${events.filter((e) => e.kind === "check").length} checks` : "", recommendation: inv.recommendation ? (inv.recommendation.winner_id ? speed(inv.recommendation.speedup) : "No change") : "",
  };
  return (
    <ol className="mt-2 grid grid-cols-5 gap-1.5" aria-label="Progress">
      {STAGES.map((s, i) => {
        // Experiments and validation alternate for each candidate, so both are active together.
        const loop = (inv.stage === "experiments" || inv.stage === "validation") && (s === "experiments" || s === "validation");
        const now = isActive(inv.status) && (i === at || loop), past = !now && i < at;
        return (
          <li key={s} aria-current={now ? "step" : undefined} className="min-w-0 pb-2">
            <div className="h-0.5 overflow-hidden rounded-full bg-raised">{(now || past) && <motion.div className={cn("h-full", now ? "bg-accent" : "bg-good")} initial={{ width: 0 }} animate={now ? { width: ["15%", "85%", "15%"] } : { width: "100%" }} transition={now ? { duration: 2.4, repeat: Infinity, ease: "easeInOut" } : { duration: 0.4 }} />}</div>
            <p className={cn("mt-1.5 flex items-center gap-1.5 truncate text-xs", now ? "font-medium text-ink" : past ? "text-ink-2" : "text-ink-3")}>{past && <Check className="size-3 shrink-0 text-good" />}{label(s)}<span className="hidden truncate font-normal text-ink-3 md:inline">{notes[s]}</span></p>
          </li>
        );
      })}
    </ol>
  );
}

function PlanWait() {
  return <div className="flex h-full flex-col items-center justify-center gap-4 p-6" role="status"><Skeleton className="h-16 w-44" /><div className="flex gap-4"><Skeleton className="h-16 w-44" /><Skeleton className="h-16 w-44" /></div><p className="text-ink-3">Running the query in the sandbox</p></div>;
}

function Left({ inv, onNode }: { inv: Investigation; onNode: (n: string) => void }) {
  const schema = useQuery({ queryKey: ["schema", inv.connection_id], queryFn: () => api<Catalog>(`/connections/${inv.connection_id}/schema`), staleTime: 60_000 });
  const used = Object.values(schema.data?.tables ?? {}).filter((t) => new RegExp(`\\b${t.name}\\b`, "i").test(inv.sql));
  return (
    <section className="min-h-0 overflow-y-auto" aria-label="Query and database">
      <h2 className="flex h-10 items-center border-b px-4 font-semibold">Query</h2>
      <Sql code={inv.formatted_sql || inv.sql} className="max-h-80 overflow-auto rounded-none border-0 border-b bg-transparent" />
      {inv.baseline && <div className="border-b px-4 py-3"><p className="text-xs text-ink-3">Baseline, median of {inv.baseline.runs_ms.length} runs</p><p className="tnum text-xl font-semibold tracking-tight">{ms(inv.baseline.median_ms)}</p><p className="tnum text-xs text-ink-3">{int(inv.baseline.rows)} rows, {int(inv.baseline.hit_blocks + inv.baseline.read_blocks)} buffers</p></div>}
      <h2 className="border-b px-4 py-2 font-semibold">Bottlenecks</h2>
      {inv.findings ? <FindingList findings={inv.findings} onPick={onNode} /> : isActive(inv.status) ? <div className="flex flex-col gap-2 p-4"><Skeleton className="h-10" /><Skeleton className="h-10" /></div> : <p className="px-4 py-3 text-ink-3">None recorded.</p>}
      <h2 className="border-y px-4 py-2 font-semibold">Tables</h2>
      <ul className="divide-y">{used.map((t) => <li key={t.name} className="px-4 py-2"><p className="flex justify-between font-mono text-xs"><span>{t.name}</span><span className="tnum text-ink-3">{int(t.rows)} rows, {bytes(t.bytes)}</span></p><p className="mt-0.5 truncate font-mono text-[11px] text-ink-3" title={t.indexes.map((i) => i.definition).join("\n")}>{t.indexes.map((i) => `(${i.columns.join(", ")})`).join(" ") || "no indexes"}</p></li>)}</ul>
    </section>
  );
}

function Experiment({ c, live, testing, winner, picked, onPick, baseline }: { c: Candidate; live?: { before: number[]; after: number[]; of: number }; testing: boolean; winner: boolean; picked: boolean; onPick: () => void; baseline: number | null }) {
  const before = c.measurement?.baseline.runs_ms ?? live?.before ?? [], after = c.measurement?.candidate.runs_ms ?? live?.after ?? [];
  return (
    <li className={cn("relative", picked && "bg-raised", testing && "bg-accent-soft/40")}>
      <button onClick={onPick} aria-pressed={picked} className="grid w-full gap-x-4 gap-y-1.5 px-4 py-2.5 text-left hover:bg-raised/60 md:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)_7.5rem]">
        <div className="min-w-0">
          <p className="truncate font-medium">{c.title}</p>
          <p className="truncate text-xs text-ink-3">{label(c.kind)}{c.origin === "llm" && ", proposed by the model"}{c.round > 1 && `, round ${c.round}`}</p>
          <p className="mt-0.5 line-clamp-2 text-xs text-ink-2">{c.reason ?? c.hypothesis}</p>
        </div>
        <div className="min-w-0">{after.length ? <RunStrip before={before} after={after} height={36} /> : <p className="flex h-full items-center text-xs text-ink-3">{testing ? "Building the change in a fresh clone" : c.status === "proposed" ? `Waiting, baseline ${ms(baseline)}` : "Not measured"}</p>}</div>
        <div className="flex flex-row items-center gap-2 md:flex-col md:items-end md:justify-center md:gap-1">
          <span className={cn("tnum text-base font-semibold", c.status === "accepted" ? "text-good" : c.status === "rejected" ? "text-ink-3" : "")}>{c.speedup != null ? speed(c.speedup) : testing && live ? <span className="text-xs font-normal text-ink-3">run {live.after.length} of up to {live.of}</span> : null}</span>
          {testing ? <Badge tone="accent">Testing</Badge> : winner ? <Badge tone="good"><Check />Recommended</Badge> : <Verdict c={c} />}
        </div>
      </button>
    </li>
  );
}

function Trace({ events, active, onCandidate }: { events: TraceEvent[]; active: boolean; onCandidate: (id: string) => void }) {
  const [agent, setAgent] = useState("all");
  const box = useRef<HTMLOListElement>(null);
  const pinned = useRef(true);
  const rows = useMemo(() => events.filter((e) => agent === "all" || e.agent === agent), [events, agent]);
  useEffect(() => { if (pinned.current && box.current) box.current.scrollTop = active ? box.current.scrollHeight : 0; }, [rows, active]);
  const agents = [...new Set(events.map((e) => e.agent))];
  return (
    <section className="flex min-h-0 flex-col" aria-label="Decision trace">
      <div className="flex h-10 shrink-0 items-center justify-between border-b px-4"><h2 className="font-semibold">Decision trace</h2><span className="tnum text-xs text-ink-3">{events.length} steps</span></div>
      <div className="flex shrink-0 gap-1 overflow-x-auto border-b px-3 py-1.5" role="group" aria-label="Filter by agent">
        {["all", ...agents.filter((a) => AGENTS[a])].map((a) => <button key={a} aria-pressed={agent === a} onClick={() => setAgent(a)} className={cn("h-6 shrink-0 rounded-sm px-2 text-xs text-ink-3 hover:text-ink", agent === a && "bg-raised text-ink")}>{a === "all" ? "All" : AGENTS[a]}</button>)}
      </div>
      <ol ref={box} onScroll={(e) => { const t = e.currentTarget; pinned.current = t.scrollHeight - t.scrollTop - t.clientHeight < 60; }} className="max-h-[70vh] min-h-0 flex-1 overflow-y-auto xl:max-h-none" aria-live={active ? "polite" : undefined}>
        <AnimatePresence initial={false}>
          {rows.map((e, i) => {
            const cid = e.data?.candidate_id as string | undefined, tool = e.data?.tool as string | undefined;
            const bad = e.kind === "error" || (e.kind === "verdict" && !e.data?.accepted), good = e.kind === "verdict" && !!e.data?.accepted;
            return (
              <motion.li key={e.id} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.18 }} className={cn("px-4 py-2", rows[i - 1]?.agent !== e.agent && i > 0 && "border-t")}>
                {rows[i - 1]?.agent !== e.agent && <p className="mb-1 flex items-center justify-between text-[11px] font-medium text-accent"><span>{AGENTS[e.agent] ?? label(e.agent)}</span><time className="tnum font-mono font-normal text-ink-3">{new Date(e.ts).toLocaleTimeString("en-GB")}</time></p>}
                <p className={cn("flex items-start gap-1.5 font-medium", bad && "text-bad", good && "text-good", e.kind === "warning" && "text-warn")}>{good && <Check className="mt-0.5 size-3.5 shrink-0" />}{bad && <X className="mt-0.5 size-3.5 shrink-0" />}<span className="min-w-0 break-words">{e.title}</span></p>
                {e.detail && <p className="mt-0.5 break-words text-xs text-ink-2">{e.detail}</p>}
                {(tool || (cid && e.kind === "verdict")) && <p className="mt-0.5 flex gap-3 text-[11px] text-ink-3">{tool && <code className="font-mono">{tool}</code>}{cid && e.kind === "verdict" && <button className="text-accent hover:underline" onClick={() => onCandidate(cid)}>Show plan</button>}</p>}
              </motion.li>
            );
          })}
        </AnimatePresence>
        {!events.length && <li className="flex flex-col gap-2 p-4">{active ? <><Skeleton className="h-10" /><Skeleton className="h-10" /></> : <span className="text-ink-3">No steps recorded.</span>}</li>}
      </ol>
    </section>
  );
}
