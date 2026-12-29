"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { statusTone } from "@/components/evidence";
import { Page } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Badge, Dialog, Failure, Field, Input, NumberField, Panel, PanelHead, Select, Skeleton } from "@/components/ui/primitives";
import { api, post, type Connection, type ConnectionTest, type Settings, type SettingsOut } from "@/lib/api";
import { useStream } from "@/lib/use-stream";
import { ago, bytes, label } from "@/lib/utils";

type Provider = Settings["llm"]["provider"];
const PROVIDERS: { value: Provider; label: string }[] = [{ value: "anthropic", label: "Anthropic" }, { value: "openai", label: "OpenAI" }, { value: "gemini", label: "Google Gemini" }];
interface Health { status: string; checks: Record<string, string>; workers: number }

export default function SettingsPage() {
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api<SettingsOut>("/settings") });
  const connections = useQuery({ queryKey: ["connections"], queryFn: () => api<Connection[]>("/connections"), refetchInterval: 5000 });
  const [adding, setAdding] = useState(false);
  return (
    <Page title="Connections & Settings">
      {(settings.error || connections.error) && <Failure error={settings.error ?? connections.error} />}
      <div className="flex flex-col gap-4">
        <Panel>
          <PanelHead title="Connections" hint="read-only, copied into the sandbox"><Button size="sm" onClick={() => setAdding(true)}><Plus />Add connection</Button></PanelHead>
          {connections.isPending ? <Skeleton className="m-4 h-20" /> : <ul className="divide-y">{connections.data?.map((c) => <Row key={c.id} c={c} admin={settings.data?.dataset_admin ?? false} />)}</ul>}
        </Panel>
        {settings.data ? <Form data={settings.data} /> : <Skeleton className="h-80" />}
        <HealthPanel />
      </div>
      <Add open={adding} setOpen={setAdding} />
    </Page>
  );
}

function Row({ c, admin }: { c: Connection; admin: boolean }) {
  const client = useQueryClient();
  const [size, setSize] = useState("medium");
  const [confirm, setConfirm] = useState<"dataset" | "delete" | null>(null);
  const refresh = () => { void client.invalidateQueries({ queryKey: ["connections"] }); void client.invalidateQueries({ queryKey: ["schema", c.id] }); };
  const running = c.snapshot_status === "running";
  useStream(running ? `snap-${c.id}` : null, { onEvent: (e) => { if (Date.now() - Date.parse(e.ts) > 20_000) return; if (e.kind === "finish") toast.success(`${e.title}. ${e.detail}`); if (e.kind === "error") toast.error(e.detail ?? e.title); refresh(); } });
  const test = useMutation({ mutationFn: () => post<ConnectionTest>(`/connections/${c.id}/test`), onSuccess: (t) => { toast.success(`Connected to PostgreSQL ${t.server_version}, ${t.tables} tables`); t.warnings.forEach((w) => toast.warning(w)); } });
  const snap = useMutation({ mutationFn: () => post(`/connections/${c.id}/snapshot`), onSuccess: refresh });
  const data = useMutation({ mutationFn: () => post("/connections/demo/dataset", { size }), onSuccess: () => { setConfirm(null); refresh(); } });
  const drop = useMutation({ mutationFn: () => api(`/connections/${c.id}`, { method: "DELETE" }), onSuccess: () => { setConfirm(null); toast.success("Connection removed"); refresh(); } });
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="flex items-center gap-2 font-medium">{c.name}<Badge tone={c.snapshot_status === "ready" ? "good" : c.snapshot_status === "failed" ? "bad" : statusTone(c.snapshot_status)}>{c.snapshot_status === "ready" ? "Snapshot ready" : `Snapshot ${c.snapshot_status}`}</Badge></p>
        <p className="truncate font-mono text-xs text-ink-3">{c.username}@{c.host}:{c.port}/{c.dbname}</p>
        <p className="text-xs text-ink-3">{c.snapshot_error ?? (c.snapshot_at ? `${bytes(c.snapshot_bytes)} copied ${ago(c.snapshot_at)}` : "Not copied yet")}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {c.is_demo && admin && <><Select label="Dataset size" value={size} onChange={setSize} options={[{ value: "small", label: "Small dataset" }, { value: "medium", label: "Medium dataset" }, { value: "large", label: "Large dataset" }]} /><Button onClick={() => setConfirm("dataset")} disabled={running}>Regenerate</Button></>}
        <Button onClick={() => test.mutate()} disabled={test.isPending}>{test.isPending ? "Testing" : "Test"}</Button>
        <Button onClick={() => snap.mutate()} disabled={running || snap.isPending}><RefreshCw className={running ? "animate-spin" : ""} />{running ? "Copying" : "Refresh snapshot"}</Button>
        {!c.is_demo && <Button variant="danger" aria-label={`Remove ${c.name}`} onClick={() => setConfirm("delete")}><Trash2 /></Button>}
      </div>
      <Dialog open={confirm !== null} onOpenChange={(v) => !v && setConfirm(null)} title={confirm === "delete" ? `Remove ${c.name}` : "Regenerate the demo dataset"} description={confirm === "delete" ? "Deletes the stored credentials, the sandbox copy and this connection's investigations. Your database is not touched." : `Replaces the demo shop tables with the ${size} dataset. Past results stay, but were measured on the old data.`}>
        <div className="flex justify-end gap-2 p-4"><Button onClick={() => setConfirm(null)}>Keep it</Button>{confirm === "delete" ? <Button variant="danger" onClick={() => drop.mutate()} disabled={drop.isPending}>Remove</Button> : <Button variant="primary" onClick={() => data.mutate()} disabled={data.isPending}>Regenerate</Button>}</div>
      </Dialog>
    </li>
  );
}

function Form({ data }: { data: SettingsOut }) {
  const client = useQueryClient();
  const [s, setS] = useState(data.settings);
  const [key, setKey] = useState("");
  const provider = s.llm.provider;
  const save = useMutation({ mutationFn: () => api<SettingsOut>("/settings", { method: "PUT", body: s }), onSuccess: (r) => { client.setQueryData(["settings"], r); setS(r.settings); toast.success("Settings saved"); } });
  const saveKey = useMutation({ mutationFn: () => api<SettingsOut>("/settings/llm-key", { method: "PUT", body: { provider, key } }), onSuccess: () => { setKey(""); toast.success("Key stored encrypted"); void client.invalidateQueries({ queryKey: ["settings"] }); } });
  const dropKey = useMutation({ mutationFn: () => api(`/settings/llm-key/${provider}`, { method: "DELETE" }), onSuccess: () => { toast.success("Key removed"); void client.invalidateQueries({ queryKey: ["settings"] }); } });
  const t = s.thresholds, b = s.budget;
  const dirty = JSON.stringify(s) !== JSON.stringify(data.settings);
  const price = (k: "input_price_per_mtok" | "output_price_per_mtok") => <Input type="number" min={0} step="any" value={s.llm[k] ?? ""} onChange={(e) => setS({ ...s, llm: { ...s.llm, [k]: e.target.value === "" ? null : Number(e.target.value) } })} />;
  return (
    <Panel>
      <PanelHead title="Mode">{dirty && <span className="text-xs text-warn">Unsaved changes</span>}<Button size="sm" variant="primary" disabled={!dirty || save.isPending || (s.mode === "ai" && !s.llm.model)} onClick={() => save.mutate()}>Save settings</Button></PanelHead>
      <div role="radiogroup" aria-label="Mode" className="grid gap-px bg-line md:grid-cols-2">
        {([["deterministic", "Deterministic", "18 rewrite rules and index analysis. No API key, no cost, repeatable proposals."], ["ai", "AI", "A language model proposes further candidates and writes the summary. The same measurements and safety checks decide."]] as const).map(([v, name, text]) => (
          <button key={v} role="radio" aria-checked={s.mode === v} onClick={() => setS({ ...s, mode: v })} className="flex items-start gap-3 bg-panel px-4 py-3 text-left hover:bg-raised">
            <span className={`mt-0.5 size-4 shrink-0 rounded-full border-2 ${s.mode === v ? "border-[5px] border-accent" : "border-line-strong"}`} /><span><span className="font-medium">{name}</span><span className="block text-ink-3">{text}</span></span>
          </button>
        ))}
      </div>
      {s.mode === "ai" && <div className="grid gap-4 border-t p-4 md:grid-cols-3">
        <Field label="Provider"><Select label="Provider" value={provider} onChange={(v) => setS({ ...s, llm: { ...s.llm, provider: v as Provider, model: v === "anthropic" ? "claude-opus-5-6" : "" } })} options={PROVIDERS} /></Field>
        <Field label="Model" hint={s.llm.model ? undefined : "Enter the model id from your provider"}><Input value={s.llm.model} onChange={(e) => setS({ ...s, llm: { ...s.llm, model: e.target.value.trim() } })} /></Field>
        <Field label="Custom endpoint (optional)"><Input type="url" placeholder="https://" value={s.llm.base_url ?? ""} onChange={(e) => setS({ ...s, llm: { ...s.llm, base_url: e.target.value || null } })} /></Field>
        <div className="flex flex-col gap-1"><span className="text-xs font-medium text-ink-2">API key</span><div className="flex gap-2"><Input type="password" autoComplete="off" aria-label="API key" placeholder={data.keys[provider] ?? "Not set"} value={key} onChange={(e) => setKey(e.target.value)} /><Button onClick={() => saveKey.mutate()} disabled={key.length < 8 || saveKey.isPending}>Store</Button>{data.keys[provider] && <Button variant="danger" onClick={() => dropKey.mutate()}>Remove</Button>}</div><span className="text-xs text-ink-3">Encrypted at rest and never shown again.</span></div>
        <Field label="Input price ($ per million tokens)" hint="Used only for the cost estimate">{price("input_price_per_mtok")}</Field>
        <Field label="Output price ($ per million tokens)">{price("output_price_per_mtok")}</Field>
      </div>}
      <h2 className="border-y px-4 py-2.5 font-semibold">Default limits and effort</h2>
      <div className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <NumberField label="Minimum speedup" unit="x" min={1.01} max={100} step={0.05} value={t.min_speedup} onChange={(v) => setS({ ...s, thresholds: { ...t, min_speedup: v } })} />
        <NumberField label="Minimum time saved" unit="ms" min={0} max={100000} step={0.05} value={t.min_saving_ms} onChange={(v) => setS({ ...s, thresholds: { ...t, min_saving_ms: v } })} />
        <NumberField label="Maximum write slowdown" unit="%" min={0} max={1000} value={t.max_write_regression_pct} onChange={(v) => setS({ ...s, thresholds: { ...t, max_write_regression_pct: v } })} />
        <NumberField label="Maximum index size" unit="% of table" min={0} max={1000} value={t.max_storage_overhead_pct} onChange={(v) => setS({ ...s, thresholds: { ...t, max_storage_overhead_pct: v } })} />
        <NumberField label="Maximum index size" unit="MB" min={1} max={100000} value={t.max_storage_mb} onChange={(v) => setS({ ...s, thresholds: { ...t, max_storage_mb: v } })} />
        <NumberField label="Candidates per round" min={1} max={12} value={b.max_candidates} onChange={(v) => setS({ ...s, budget: { ...b, max_candidates: v } })} />
        <NumberField label="Rounds" min={1} max={3} value={b.max_rounds} onChange={(v) => setS({ ...s, budget: { ...b, max_rounds: v } })} />
        <NumberField label="Measuring time per candidate" unit="s" min={1} max={60} value={b.measure_seconds} onChange={(v) => setS({ ...s, budget: { ...b, measure_seconds: v } })} />
        <NumberField label="Statement timeout" unit="s" min={1} max={120} value={b.statement_timeout_s} onChange={(v) => setS({ ...s, budget: { ...b, statement_timeout_s: v } })} />
      </div>
    </Panel>
  );
}

function HealthPanel() {
  const q = useQuery({ queryKey: ["health"], queryFn: () => api<Health>("/health/ready"), refetchInterval: 15_000 });
  const rows: [string, string, boolean][] = q.data ? [...Object.entries(q.data.checks).map(([k, v]): [string, string, boolean] => [label(k), v, v === "ok"]), ["Worker", q.data.workers ? `${q.data.workers} online` : "No answer, busy or stopped", q.data.workers > 0]] : [];
  return <Panel><PanelHead title="Services" />{q.isError ? <div className="p-3"><Failure error={q.error} retry={() => q.refetch()} /></div> : <ul className="grid gap-px bg-line sm:grid-cols-2 lg:grid-cols-4">{rows.map(([k, v, ok]) => <li key={k} className="flex items-center justify-between bg-panel px-4 py-2.5"><span>{k}</span><Badge tone={ok ? "good" : "warn"}>{v}</Badge></li>)}</ul>}</Panel>;
}

const BLANK = { name: "", host: "", port: 5432, dbname: "", username: "", password: "", sslmode: "require" };
function Add({ open, setOpen }: { open: boolean; setOpen: (v: boolean) => void }) {
  const client = useQueryClient();
  const [f, setF] = useState(BLANK);
  const [result, setResult] = useState<ConnectionTest | null>(null);
  const body = { ...f, password: f.password || null };
  const set = (k: keyof typeof BLANK) => (e: React.ChangeEvent<HTMLInputElement>) => { setResult(null); setF({ ...f, [k]: k === "port" ? Number(e.target.value) : e.target.value }); };
  const test = useMutation({ mutationFn: () => post<ConnectionTest>("/connections/test", body), onSuccess: setResult, onError: () => {} });
  const add = useMutation({ mutationFn: async () => { const c = await post<Connection>("/connections", body); await post(`/connections/${c.id}/snapshot`); return c; }, onSuccess: () => { setOpen(false); setF(BLANK); setResult(null); toast.success("Connection added. Copying it into the sandbox."); void client.invalidateQueries({ queryKey: ["connections"] }); }, onError: () => {} });
  const err = add.error ?? test.error;
  return (
    <Dialog open={open} onOpenChange={setOpen} title="Add connection" description="Use a role that can only SELECT.">
      <form className="grid grid-cols-2 gap-3 p-4" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
        <div className="col-span-2"><Field label="Name"><Input required value={f.name} onChange={set("name")} /></Field></div>
        <Field label="Host"><Input required value={f.host} onChange={set("host")} /></Field>
        <Field label="Port"><Input required type="number" min={1} max={65535} value={f.port} onChange={set("port")} /></Field>
        <Field label="Database"><Input required value={f.dbname} onChange={set("dbname")} /></Field>
        <Field label="User"><Input required autoComplete="off" value={f.username} onChange={set("username")} /></Field>
        <Field label="Password"><Input type="password" autoComplete="new-password" value={f.password} onChange={set("password")} /></Field>
        <Field label="TLS"><Select label="TLS" value={f.sslmode} onChange={(v) => setF({ ...f, sslmode: v })} options={["disable", "prefer", "require", "verify-ca", "verify-full"].map((v) => ({ value: v, label: v }))} /></Field>
        {err && <div className="col-span-2"><Failure error={err} /></div>}
        {result && <div className="col-span-2 rounded-md bg-good-soft px-3 py-2 text-good">PostgreSQL {result.server_version}, {result.tables} tables, {bytes(result.bytes)}{result.warnings.map((w) => <p key={w} className="text-warn">{w}</p>)}</div>}
        <div className="col-span-2 flex justify-end gap-2"><Button onClick={() => test.mutate()} disabled={test.isPending || !f.host}>{test.isPending ? "Testing" : "Test"}</Button><Button type="submit" variant="primary" disabled={add.isPending}>{add.isPending ? "Adding" : "Add and copy"}</Button></div>
      </form>
    </Dialog>
  );
}
