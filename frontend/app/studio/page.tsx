"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, KeyRound, Play, ScanSearch } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { toast } from "sonner";
import { FindingList } from "@/components/findings";
import { PlanTree } from "@/components/plan-tree";
import { SqlEditor } from "@/components/sql";
import { Button } from "@/components/ui/button";
import { Badge, Empty, Failure, Input, NumberField, Select, Skeleton, Tabs, TabsContent, TabsList, TabsTrigger, Tip } from "@/components/ui/primitives";
import { api, post, type Budget, type Catalog, type Connection, type Finding, type Investigation, type Plan, type Sample, type SettingsOut, type Summary, type Thresholds } from "@/lib/api";
import { ago, bytes, cn, int, label, ms } from "@/lib/utils";

const DRAFT = "provenquery.draft";
const START = "-- Paste a slow SELECT, or pick a sample on the left.\nSELECT id, status, total_amount, created_at\nFROM orders\nWHERE customer_id = 1234\nORDER BY created_at DESC;";

export default function StudioPage() {
  return <Suspense fallback={<Skeleton className="m-6 h-96" />}><Loader /></Suspense>;
}

function Loader() {
  const params = useSearchParams();
  const from = params.get("from");
  const sample = params.get("sample");
  const parent = useQuery({ queryKey: ["investigation", from], queryFn: () => api<Investigation>(`/investigations/${from}`), enabled: !!from });
  const samples = useQuery({ queryKey: ["samples"], queryFn: () => api<Sample[]>("/samples"), staleTime: Infinity });
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api<SettingsOut>("/settings") });
  const connections = useQuery({ queryKey: ["connections"], queryFn: () => api<Connection[]>("/connections") });
  const error = settings.error ?? connections.error ?? samples.error ?? parent.error;
  if (error) return <div className="p-6"><Failure error={error} retry={() => { void settings.refetch(); void connections.refetch(); void samples.refetch(); }} /></div>;
  if (!settings.data || !connections.data || !samples.data || (from && !parent.data)) return <Skeleton className="m-6 h-[70vh]" />;
  const winner = parent.data?.items.find((c) => c.id === parent.data.recommendation?.winner_id);
  const base = params.get("base") === "winner" && winner ? winner.sql : parent.data?.formatted_sql;
  const initial = base ?? samples.data.find((s) => s.key === sample)?.sql ?? (typeof window !== "undefined" ? localStorage.getItem(DRAFT) : null) ?? START;
  return <Studio key={`${from}-${sample}`} initial={initial} parent={parent.data ?? null} samples={samples.data} settings={settings.data} connections={connections.data} />;
}

function Studio({ initial, parent, samples, settings, connections }: { initial: string; parent: Investigation | null; samples: Sample[]; settings: SettingsOut; connections: Connection[] }) {
  const router = useRouter();
  const client = useQueryClient();
  const [sql, setSqlState] = useState(initial);
  const [conn, setConn] = useState(parent?.connection_id ?? connections[0]?.id ?? "demo");
  const [thresholds, setThresholds] = useState<Thresholds>(settings.settings.thresholds);
  const [budget, setBudget] = useState<Budget>(settings.settings.budget);
  const setSql = (v: string) => { setSqlState(v); localStorage.setItem(DRAFT, v); };
  const connection = connections.find((c) => c.id === conn);
  const ready = connection?.snapshot_status === "ready";
  const schema = useQuery({ queryKey: ["schema", conn], queryFn: () => api<Catalog>(`/connections/${conn}/schema`), staleTime: 60_000 });
  const analyze = useMutation({ mutationFn: () => post<{ plan: Plan; findings: Finding[]; executed: boolean }>("/analyze", { connection_id: conn, sql }), onError: () => {} });
  const optimize = useMutation({
    mutationFn: () => post<Summary>("/investigations", { connection_id: conn, sql, thresholds, budget, parent_id: parent?.id }),
    onSuccess: (inv) => { void client.invalidateQueries({ queryKey: ["investigations"] }); toast.success("Investigation queued"); router.push(`/investigations/${inv.id}`); },
    onError: () => {},
  });
  const words = useMemo(() => schema.data && Object.fromEntries(Object.values(schema.data.tables).map((t) => [t.name, t.columns.map((c) => c.name)])), [schema.data]);
  const [node, setNode] = useState<string | null>(null);

  return (
    <div className="flex min-h-full flex-col xl:h-dvh xl:min-h-0">
      <header className="flex flex-wrap items-center gap-2 border-b bg-panel px-4 py-2">
        <h1 className="mr-2 text-sm font-semibold">Query Studio</h1>
        <Select label="Connection" value={conn} onChange={(v) => { setConn(v); analyze.reset(); }} options={connections.map((c) => ({ value: c.id, label: c.name }))} />
        {!ready && <Badge tone="warn">Snapshot {connection?.snapshot_status ?? "missing"}</Badge>}
        {parent && <Badge tone="accent">Next version of {parent.title}</Badge>}
        <div className="ml-auto flex gap-2">
          <Tip text="Runs EXPLAIN ANALYZE once in the sandbox copy. Nothing is stored."><Button onClick={() => { setNode(null); analyze.mutate(); }} disabled={analyze.isPending || !sql.trim()}><ScanSearch />{analyze.isPending ? "Analyzing" : "Analyze"}</Button></Tip>
          <Button variant="primary" onClick={() => optimize.mutate()} disabled={optimize.isPending || !sql.trim()}><Play />{optimize.isPending ? "Starting" : "Optimize"}</Button>
        </div>
      </header>
      <div className="grid min-h-0 flex-1 xl:grid-cols-[272px_minmax(0,1fr)_248px]">
        <aside className="min-h-0 border-b xl:border-b-0 xl:border-r"><Side samples={samples} schema={schema} conn={conn} onPick={(s) => { setSql(s); analyze.reset(); }} insert={(t) => setSql(`${sql.trimEnd()}\n${t}`)} /></aside>
        <div className="flex min-h-0 min-w-0 flex-col">
          <div className="h-72 shrink-0 border-b xl:h-[42%]"><SqlEditor value={sql} onChange={setSql} onRun={() => optimize.mutate()} tables={words} /></div>
          <div className="min-h-0 flex-1 xl:overflow-y-auto">
            {(optimize.error || analyze.error) && <div className="p-3"><Failure error={optimize.error ?? analyze.error} /></div>}
            {analyze.isPending && <div className="flex flex-col gap-2 p-4" aria-live="polite"><Skeleton className="h-6 w-56" /><Skeleton className="h-60" /></div>}
            {analyze.data ? (
              <div className="flex flex-col">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b px-4 py-2 text-xs">
                  <span className="text-[13px] font-semibold">Plan preview</span>
                  {analyze.data.executed ? <span className="tnum text-ink-2">{ms(analyze.data.plan.execution_ms)} execution, {ms(analyze.data.plan.planning_ms)} planning, {int(analyze.data.plan.hit_blocks + analyze.data.plan.read_blocks)} buffers, one run</span> : <span className="text-warn">An experiment is being measured right now, so this shows planner estimates without running the query</span>}
                </div>
                <PlanTree key={node ?? "plan"} plan={analyze.data.plan} executed={analyze.data.executed} highlight={node} className="h-[440px]" />
                <div className="border-t"><FindingList findings={analyze.data.findings} onPick={setNode} /></div>
              </div>
            ) : !analyze.isPending && !analyze.error && !optimize.error && <Empty title="No plan yet">Analyze shows where the time goes. Optimize runs the whole investigation, and Ctrl+Enter in the editor does the same.</Empty>}
          </div>
        </div>
        <aside className="min-h-0 overflow-y-auto border-t p-4 xl:border-l xl:border-t-0">
          <h2 className="font-semibold">Acceptance limits</h2>
          <p className="mb-3 text-xs text-ink-3">A candidate that misses any of these is rejected, whatever its speed.</p>
          <div className="flex flex-col gap-3">
            <NumberField label="Minimum speedup" unit="x" min={1.01} max={100} step={0.05} value={thresholds.min_speedup} onChange={(v) => setThresholds({ ...thresholds, min_speedup: v })} />
            <NumberField label="Minimum time saved" unit="ms" min={0} max={100000} step={0.05} value={thresholds.min_saving_ms} onChange={(v) => setThresholds({ ...thresholds, min_saving_ms: v })} />
            <NumberField label="Maximum write slowdown" unit="%" min={0} max={1000} value={thresholds.max_write_regression_pct} onChange={(v) => setThresholds({ ...thresholds, max_write_regression_pct: v })} />
            <NumberField label="Maximum index size" unit="% of table" min={0} max={1000} value={thresholds.max_storage_overhead_pct} onChange={(v) => setThresholds({ ...thresholds, max_storage_overhead_pct: v })} />
          </div>
          <h2 className="mt-6 font-semibold">Effort</h2>
          <div className="mt-3 flex flex-col gap-3">
            <NumberField label="Candidates per round" min={1} max={12} value={budget.max_candidates} onChange={(v) => setBudget({ ...budget, max_candidates: v })} />
            <NumberField label="Measuring time per candidate" unit="s" min={1} max={60} value={budget.measure_seconds} onChange={(v) => setBudget({ ...budget, measure_seconds: v })} />
            <NumberField label="Statement timeout" unit="s" min={1} max={120} value={budget.statement_timeout_s} onChange={(v) => setBudget({ ...budget, statement_timeout_s: v })} />
          </div>
          <p className="mt-6 text-xs text-ink-3">{settings.settings.mode === "ai" ? `AI mode: ${settings.settings.llm.model} proposes candidates in addition to the rules.` : "Deterministic mode: candidates come from the rule engine."} Changes run only in the sandbox, never on this connection.</p>
        </aside>
      </div>
    </div>
  );
}

function Side({ samples, schema, conn, onPick, insert }: { samples: Sample[]; schema: { data?: Catalog; error: Error | null; isPending: boolean; refetch: () => unknown }; conn: string; onPick: (sql: string) => void; insert: (t: string) => void }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const history = useQuery({ queryKey: ["investigations", "studio"], queryFn: () => api<Summary[]>("/investigations?limit=60") });
  const has = (s: string) => s.toLowerCase().includes(q.toLowerCase());
  const groups = Object.entries(Object.groupBy(samples.filter((s) => has(`${s.title} ${s.category} ${s.sql}`)), (s) => s.category));
  return (
    <Tabs defaultValue={conn === "demo" ? "samples" : "schema"} className="flex h-80 flex-col xl:h-full">
      <TabsList className="shrink-0 px-4"><TabsTrigger value="samples">Samples</TabsTrigger><TabsTrigger value="schema">Schema</TabsTrigger><TabsTrigger value="history">History</TabsTrigger></TabsList>
      <div className="p-2"><Input aria-label="Filter the list" placeholder="Filter" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <TabsContent value="samples" className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {groups.map(([cat, list]) => (
          <div key={cat} className="mb-2">
            <p className="px-2 py-1 text-xs text-ink-3">{label(cat)}</p>
            {list!.map((s) => <button key={s.key} onClick={() => onPick(s.sql)} className="flex w-full items-center justify-between gap-2 rounded-md px-2 py-1 text-left hover:bg-raised"><span className="truncate">{s.title}</span>{s.trap && <Tip text={s.trap}><Badge tone="warn">Trap</Badge></Tip>}</button>)}
          </div>
        ))}
        {!groups.length && <p className="p-3 text-ink-3">Nothing matches.</p>}
      </TabsContent>
      <TabsContent value="schema" className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {schema.isPending && <Skeleton className="m-2 h-40" />}
        {schema.error && <Failure error={schema.error} retry={() => schema.refetch()} />}
        {Object.values(schema.data?.tables ?? {}).filter((t) => has(`${t.name} ${t.columns.map((c) => c.name).join(" ")}`)).map((t) => (
          <div key={t.name}>
            <button aria-expanded={open === t.name} onClick={() => setOpen(open === t.name ? null : t.name)} className="flex w-full items-center gap-1.5 rounded-md px-2 py-1 text-left hover:bg-raised">
              <ChevronRight className={cn("size-3.5 text-ink-3 transition-transform", open === t.name && "rotate-90")} /><span className="flex-1 truncate font-mono text-xs">{t.name}</span><span className="tnum text-[11px] text-ink-3">{int(t.rows)}</span>
            </button>
            {open === t.name && (
              <div className="mb-2 ml-3.5 border-l pl-2.5 text-xs">
                <p className="py-1 text-ink-3">{bytes(t.bytes)}</p>
                {t.columns.map((c) => (
                  <button key={c.name} onClick={() => insert(`${t.name}.${c.name}`)} title="Add to the editor" className="flex w-full items-center justify-between gap-2 rounded-sm px-1 py-0.5 text-left font-mono hover:bg-raised">
                    <span className="flex items-center gap-1 truncate">{c.name}{t.indexes.some((i) => i.primary && i.columns[0] === c.name) && <KeyRound className="size-3 text-ink-3" aria-label="Primary key" />}</span><span className="shrink-0 text-ink-3">{c.type}{c.nullable ? "?" : ""}</span>
                  </button>
                ))}
                <p className="mt-1.5 text-ink-3">Indexes</p>
                {t.indexes.map((i) => <p key={i.name} className="truncate px-1 font-mono" title={i.definition}>{i.columns.join(", ")} <span className="text-ink-3">{bytes(i.bytes)}</span></p>)}
              </div>
            )}
          </div>
        ))}
      </TabsContent>
      <TabsContent value="history" className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {history.data?.filter((i) => has(`${i.title} ${i.sql}`)).map((i) => <button key={i.id} onClick={() => onPick(i.sql)} className="flex w-full flex-col rounded-md px-2 py-1 text-left hover:bg-raised"><span className="truncate">{i.title}</span><span className="text-xs text-ink-3">{ago(i.created_at)}, {i.status}</span></button>)}
        {history.data?.length === 0 && <p className="p-3 text-ink-3">Queries you optimize appear here.</p>}
      </TabsContent>
    </Tabs>
  );
}
