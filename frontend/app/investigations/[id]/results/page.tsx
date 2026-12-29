"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Flag, GitBranchPlus, ShieldCheck, ShieldX } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { Stats } from "@/components/charts";
import { Checks, EquivalenceView, MeasurementTable, RunStrip, Speed, Table, Verdict, WritesTable } from "@/components/evidence";
import { PlanTree } from "@/components/plan-tree";
import { Page } from "@/components/shell";
import { CopyButton, Sql, SqlDiff } from "@/components/sql";
import { Button } from "@/components/ui/button";
import { Badge, Dialog, Empty, Failure, Field, Panel, PanelHead, Skeleton, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/primitives";
import { api, post, type Candidate, type Investigation, type Race, type Workload } from "@/lib/api";
import { useStream } from "@/lib/use-stream";
import { ago, bytes, cn, int, label, ms, pct, speed } from "@/lib/utils";

export default function Results() {
  const { id } = useParams<{ id: string }>();
  const q = useQuery({ queryKey: ["investigation", id], queryFn: () => api<Investigation>(`/investigations/${id}`) });
  const [picked, setPicked] = useState<string | null>(null);
  if (q.isError) return <div className="p-6"><Failure error={q.error} retry={() => q.refetch()} /></div>;
  if (!q.data) return <Skeleton className="m-6 h-[80vh]" />;
  const inv = q.data;
  if (inv.status !== "completed") return <Empty title="There are no results yet" action={<Button asChild><Link href={`/investigations/${id}`}>Open the investigation</Link></Button>}>This investigation is {inv.status}.</Empty>;
  const winner = inv.items.find((c) => c.id === inv.recommendation?.winner_id) ?? null;
  const cand = inv.items.find((c) => c.id === picked) ?? winner ?? inv.items[0] ?? null;
  return (
    <Page wide title={<span className="flex flex-wrap items-center gap-2">{inv.title}{inv.version > 1 && <span className="font-normal text-ink-3">v{inv.version}</span>}</span>} description={<Link href={`/investigations/${id}`} className="hover:text-ink hover:underline">Decision trace and all steps</Link>} actions={<Actions inv={inv} winner={winner} />}>
      <Headline inv={inv} winner={winner} />
      {cand && (
        <div className="mt-4 grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
          <Panel className="self-start">
            <PanelHead title="Candidates" hint="best first" />
            <ul className="divide-y">
              {[...inv.items].sort((a, b) => (a.rank ?? 99) - (b.rank ?? 99) || (b.speedup ?? 0) - (a.speedup ?? 0)).map((c) => (
                <li key={c.id}><button onClick={() => setPicked(c.id)} aria-pressed={c.id === cand.id} className={cn("flex w-full flex-col gap-1 border-l-2 border-transparent px-4 py-2.5 text-left hover:bg-raised", c.id === cand.id && "border-accent bg-raised")}>
                  <span className="flex items-start justify-between gap-2"><span className="min-w-0 font-medium">{c.title}</span><Speed v={c.speedup} className="shrink-0 text-xs" /></span>
                  <span>{c.id === winner?.id ? <Badge tone="good">Recommended</Badge> : <Verdict c={c} />}</span>
                </button></li>
              ))}
            </ul>
          </Panel>
          <CandidateView key={cand.id} inv={inv} c={cand} isWinner={cand.id === winner?.id} />
        </div>
      )}
    </Page>
  );
}

function Headline({ inv, winner }: { inv: Investigation; winner: Candidate | null }) {
  const m = winner?.measurement;
  return (
    <div className="flex flex-col gap-4">
      <Panel className="px-5 py-4">
        <div className="flex items-start gap-3">
          {winner ? <ShieldCheck className="mt-0.5 size-5 shrink-0 text-good" aria-hidden /> : <ShieldX className="mt-0.5 size-5 shrink-0 text-ink-3" aria-hidden />}
          <div className="min-w-0">
            <p className="text-base font-semibold">{inv.recommendation?.headline}</p>
            <p className="mt-1 max-w-4xl text-ink-2">{inv.recommendation?.summary}</p>
            <p className="mt-1.5 text-xs text-ink-3">{inv.recommendation?.narrated_by && inv.recommendation.narrated_by !== "rules" ? `Written by ${inv.recommendation.narrated_by}, numbers checked against the measurements.` : "Written from the measurements by rules."} {inv.decision && <span className="text-ink-2">Marked as {inv.decision}{inv.decided_at && ` ${ago(inv.decided_at)}`}{inv.decision_note && `: ${inv.decision_note}`}</span>}</p>
          </div>
        </div>
      </Panel>
      {winner && m && <Stats items={[
        { label: "Speedup", value: <span className="text-good">{speed(m.speedup)}</span>, note: `95% CI ${speed(m.ci_low)} to ${speed(m.ci_high)}` },
        { label: "Median latency", value: ms(m.candidate.median_ms), note: `was ${ms(m.baseline.median_ms)}` },
        { label: "Buffers touched", value: int(m.candidate.hit_blocks + m.candidate.read_blocks), note: `was ${int(m.baseline.hit_blocks + m.baseline.read_blocks)}` },
        { label: "Results", value: winner.equivalence?.verdict === "equivalent" ? "Identical" : label(winner.equivalence?.verdict), note: `${int(winner.equivalence?.orig_rows)} rows compared` },
        { label: "Slowest write", value: winner.writes ? pct(winner.writes.worst_regression_pct) : "No change", note: winner.writes ? "worst INSERT, UPDATE or DELETE" : "no index added" },
        { label: "Storage", value: winner.storage?.index_bytes ? bytes(winner.storage.index_bytes) : "None", note: winner.storage?.overhead_pct ? `${winner.storage.overhead_pct.toFixed(0)}% of the table` : "no index added" },
      ]} />}
    </div>
  );
}

function CandidateView({ inv, c, isWinner }: { inv: Investigation; c: Candidate; isWinner: boolean }) {
  const same = c.kind === "index";
  return (
    <Tabs defaultValue="summary" className="min-w-0">
      <TabsList><TabsTrigger value="summary">Evidence</TabsTrigger><TabsTrigger value="sql">Change</TabsTrigger><TabsTrigger value="plans">Plans</TabsTrigger><TabsTrigger value="results">Equivalence</TabsTrigger><TabsTrigger value="impact">Writes and workload</TabsTrigger>{isWinner && <TabsTrigger value="scripts">Scripts</TabsTrigger>}</TabsList>
      <TabsContent value="summary" className="mt-4 grid gap-4 2xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <Panel>
          <PanelHead title={c.title}><Verdict c={c} /></PanelHead>
          <div className="px-4 py-3">
            {c.reason && <p className="mb-3 text-ink-2">{c.reason}</p>}
            {c.measurement ? (<><RunStrip before={c.measurement.baseline.runs_ms} after={c.measurement.candidate.runs_ms} height={56} /><p className="mt-2 text-xs text-ink-3">Each dot is one run. Runs alternate ({c.measurement.order}), {c.measurement.warmups} warm-up runs discarded, p = {c.measurement.p_value < 0.001 ? "<0.001" : c.measurement.p_value.toFixed(3)}.{c.measurement.notes.length > 0 && ` ${c.measurement.notes.join(". ")}.`}</p></>) : <p className="text-ink-3">Rejected before it was measured, so there are no timings.</p>}
          </div>
          {c.measurement && <div className="border-t"><MeasurementTable m={c.measurement} /></div>}
        </Panel>
        <div className="flex flex-col gap-4">
          <Panel><PanelHead title="Safety audit" hint="decided by code, not by a model" /><div className="px-4 py-1">{c.checks?.length ? <Checks checks={c.checks} /> : <p className="py-3 text-ink-3">No check was reached.</p>}</div></Panel>
          <Panel><PanelHead title="Hypothesis" hint={c.origin === "llm" ? "from the model" : "from the rule engine"} /><div className="flex flex-col gap-2 px-4 py-3 text-ink-2"><p>{c.hypothesis}</p><p>Expected: {c.expected_benefit}</p>{c.risks.length > 0 && <ul className="list-disc pl-4">{c.risks.map((r) => <li key={r}>{r}</li>)}</ul>}</div></Panel>
        </div>
      </TabsContent>
      <TabsContent value="sql" className="mt-4 flex flex-col gap-4">
        {c.ddl.length > 0 && <Panel><PanelHead title={c.ddl.length > 1 ? "New indexes" : "New index"} /><div className="p-3"><Sql code={c.ddl.map((d) => `${d.replace(/;$/, "")};`).join("\n")} /></div></Panel>}
        <Panel><PanelHead title="SQL" hint={same ? "unchanged, the fix is the index" : "original on the left, candidate on the right"} /><div className="p-3">{same ? <Sql code={inv.formatted_sql} /> : <SqlDiff before={inv.formatted_sql} after={c.sql} />}</div></Panel>
      </TabsContent>
      <TabsContent value="plans" className="mt-4 grid gap-4 2xl:grid-cols-2">
        {[{ t: "Original", p: inv.plan }, { t: "Candidate", p: c.plan }].map(({ t, p }) => (
          <Panel key={t}><PanelHead title={t} hint={p ? `${ms(p.execution_ms)}, ${int(p.hit_blocks + p.read_blocks)} buffers` : undefined} />{p ? <PlanTree plan={p} className="h-[560px]" /> : <Empty title="No plan captured" />}</Panel>
        ))}
      </TabsContent>
      <TabsContent value="results" className="mt-4"><Panel><PanelHead title="Result comparison" /><div className="p-4">{c.equivalence ? <EquivalenceView e={c.equivalence} sameSql={same} /> : <p className="text-ink-3">The candidate failed an earlier check, so its results were not compared.</p>}</div></Panel></TabsContent>
      <TabsContent value="impact" className="mt-4 flex flex-col gap-4">
        <Panel><PanelHead title="Write cost" hint={c.writes ? `median of ${c.writes.runs} runs per statement` : undefined} />{c.writes ? <WritesTable w={c.writes} /> : <p className="p-4 text-ink-3">{same ? "Not reached, the candidate failed an earlier check." : "This change adds no index, so writes are unaffected."}</p>}</Panel>
        {c.storage?.indexes && c.storage.indexes.length > 0 && <Panel><PanelHead title="Storage" hint={`${bytes(c.storage.index_bytes)}, ${c.storage.overhead_pct?.toFixed(0)}% of the table`} /><Table head={["Index", "Table", "Size"]} numeric={[2]} rows={c.storage.indexes.map((i) => [<code key="n" className="font-mono text-xs">{i.name}</code>, i.table, bytes(i.bytes)])} /></Panel>}
        {c.ddl.length > 0 && <WorkloadPanel c={c} />}
      </TabsContent>
      {isWinner && <TabsContent value="scripts" className="mt-4 grid gap-4 2xl:grid-cols-2">
        {[["Implementation", inv.recommendation?.implementation], ["Rollback", inv.recommendation?.rollback]].map(([t, s]) => <Panel key={t}><PanelHead title={t}>{s && <CopyButton text={s} label="Copy" />}</PanelHead><div className="p-3"><Sql code={s ?? ""} copy={false} /></div></Panel>)}
        <p className="text-xs text-ink-3 2xl:col-span-2">ProvenQuery never applies this to your database. Review it, then run it yourself.</p>
      </TabsContent>}
    </Tabs>
  );
}

function WorkloadPanel({ c }: { c: Candidate }) {
  const client = useQueryClient();
  const q = useQuery({ queryKey: ["candidate", c.id], queryFn: () => api<Candidate>(`/candidates/${c.id}`), initialData: c, refetchInterval: (s) => (s.state.data?.workload?.status === "running" ? 2500 : false) });
  const w: Workload | null = q.data.workload;
  const [step, setStep] = useState<{ step: number; of: number; label: string } | null>(null);
  const running = w?.status === "running";
  useStream(running ? `wl${c.id.slice(0, 14)}` : null, { onTick: (t) => setStep({ step: Number(t.step), of: Number(t.of), label: String(t.label) }) });
  const start = useMutation({ mutationFn: () => post(`/candidates/${c.id}/workload`), onSuccess: () => { setStep(null); void client.invalidateQueries({ queryKey: ["candidate", c.id] }); } });
  const changed = w?.reads?.filter((r) => r.verdict !== "unchanged") ?? [];
  return (
    <Panel>
      <PanelHead title="Workload impact" hint="other queries on the same tables, measured with and without the index"><Button size="sm" onClick={() => start.mutate()} disabled={running || start.isPending}>{running ? "Measuring" : w ? "Measure again" : "Simulate workload"}</Button></PanelHead>
      {running && <p role="status" className="px-4 py-3 text-ink-2">{step ? `Step ${step.step} of ${step.of}: ${step.label}` : "Preparing a sandbox"}</p>}
      {w?.status === "failed" && <div className="p-3"><Failure error={new Error(w.error)} /></div>}
      {!w && <p className="p-4 text-ink-3">An index that helps one query can slow others or change their plans. This runs the related sample queries and writes against a fresh clone.</p>}
      {w?.reads && <>
        <p className="border-b px-4 py-2.5 text-ink-2">{changed.length ? `${changed.filter((r) => r.verdict === "faster").length} faster, ${changed.filter((r) => r.verdict === "slower").length} slower, ${w.reads.length - changed.length} unchanged.` : `None of the ${w.reads.length} related queries changed.`} Differences under {w.noise_pct?.toFixed(0)}% count as noise.</p>
        <Table head={["Query", "Without", "With", "Change", ""]} numeric={[1, 2, 3]} rows={w.reads.map((r) => [<span key="l" title={r.sql}>{r.label}</span>, ms(r.before_ms), ms(r.after_ms), pct(r.change_pct), <Badge key="v" tone={r.verdict === "faster" ? "good" : r.verdict === "slower" ? "bad" : "neutral"}>{label(r.verdict)}</Badge>])} />
      </>}
      {w?.writes && <div className="border-t"><WritesTable w={w.writes} /></div>}
    </Panel>
  );
}

function Actions({ inv, winner }: { inv: Investigation; winner: Candidate | null }) {
  const router = useRouter();
  const client = useQueryClient();
  const [open, setOpen] = useState<"adopted" | "dismissed" | null>(null);
  const [note, setNote] = useState("");
  const race = useMutation({ mutationFn: () => post<Race>(`/investigations/${inv.id}/race`), onSuccess: (r) => router.push(`/race/${r.id}`) });
  const decide = useMutation({ mutationFn: (decision: string) => post(`/investigations/${inv.id}/decision`, { decision, note: note || null }), onSuccess: () => { setOpen(null); toast.success("Decision saved"); void client.invalidateQueries({ queryKey: ["investigation", inv.id] }); } });
  return (
    <>
      <Button asChild><a href={`/api/investigations/${inv.id}/report`} download><Download />Export report</a></Button>
      <Button asChild><Link href={`/studio?from=${inv.id}${winner && winner.kind !== "index" ? "&base=winner" : ""}`}><GitBranchPlus />New version</Link></Button>
      {winner && <Button onClick={() => race.mutate()} disabled={race.isPending}><Flag />Race it</Button>}
      {winner && <><Button onClick={() => setOpen("dismissed")}>Dismiss</Button><Button variant="primary" onClick={() => setOpen("adopted")}>Mark as adopted</Button></>}
      <Dialog open={open !== null} onOpenChange={(v) => !v && setOpen(null)} title={open === "adopted" ? "Mark as adopted" : "Dismiss this recommendation"} description="Recorded in the Time Machine. Nothing is run on your database.">
        <form className="flex flex-col gap-3 p-4" onSubmit={(e) => { e.preventDefault(); if (open) decide.mutate(open); }}>
          <Field label="Note (optional)"><textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} rows={3} className="rounded-md border border-line-strong bg-panel p-2.5" /></Field>
          <div className="flex justify-end gap-2"><Button onClick={() => setOpen(null)}>Cancel</Button><Button type="submit" variant="primary" disabled={decide.isPending}>Save decision</Button></div>
        </form>
      </Dialog>
    </>
  );
}
