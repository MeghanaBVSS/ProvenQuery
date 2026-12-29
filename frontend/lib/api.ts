export interface PlanNode {
  id: string; type: string; relation: string | null; alias: string | null; index: string | null; join_type: string | null; condition: string | null; filter: string | null;
  sort_key: string[]; startup_cost: number; total_cost: number; est_rows: number; actual_rows: number; loops: number; rows_removed: number; total_ms: number; self_ms: number; self_pct: number;
  hit_blocks: number; read_blocks: number; temp_blocks: number; est_error: number; workers: number; never_executed: boolean; detail: Record<string, unknown>; flags: string[]; children: PlanNode[];
}
export interface Plan { root: PlanNode; execution_ms: number; planning_ms: number; jit_ms: number; hit_blocks: number; read_blocks: number; temp_blocks: number; bottleneck_id: string | null; shape_hash: string }
export interface Finding { code: string; severity: "high" | "medium" | "low"; title: string; detail: string; node_id: string | null; relation: string | null; evidence: Record<string, unknown> }
export interface Series { runs_ms: number[]; median_ms: number; p95_ms: number | null; mean_ms: number; min_ms: number; max_ms: number; stdev_ms: number; planning_median_ms: number; hit_blocks: number; read_blocks: number; temp_blocks: number; rows: number }
export interface Measurement { baseline: Series; candidate: Series; speedup: number; ci_low: number; ci_high: number; p_value: number; warmups: number; order: string; notes: string[] }
export interface Probe { name: string; description: string; applied: string[]; passed: boolean; orig_rows: number | null; cand_rows: number | null; missing: number; extra: number; error: string | null }
export type Cell = string | number | boolean | null;
export interface Equivalence { verdict: "equivalent" | "different" | "unverifiable"; method: string; orig_rows: number | null; cand_rows: number | null; missing_rows: number; extra_rows: number; missing_sample: Cell[][]; extra_sample: Cell[][]; columns: string[]; ordering: string; probes: Probe[]; reason: string }
export interface WriteOp { table: string; op: string; rows: number; baseline_ms: number; candidate_ms: number; regression_pct: number; baseline_wal_bytes: number; candidate_wal_bytes: number }
export interface WriteImpact { ops: WriteOp[]; worst_regression_pct: number; runs: number }
export interface Storage { index_bytes?: number; table_bytes?: number; overhead_pct?: number; build_ms?: number; indexes?: { name: string; table: string; bytes: number; definition: string }[] }
export interface Check { name: string; passed: boolean; observed: string; limit: string }
export interface Workload { status: "running" | "completed" | "failed"; error?: string; reads?: { label: string; sql: string; before_ms: number; after_ms: number; change_pct: number; verdict: string }[]; writes?: WriteImpact; storage?: Storage; noise_pct?: number }
export interface Candidate {
  id: string; investigation_id: string; ordinal: number; round: number; title: string; strategy: string; kind: string; origin: string; sql: string; ddl: string[]; hypothesis: string; expected_benefit: string;
  risks: string[]; dependencies: string[]; status: "proposed" | "accepted" | "rejected"; rejection: string | null; reason: string | null; speedup: number | null; rank: number | null; score: number | null;
  plan: Plan | null; measurement: Measurement | null; equivalence: Equivalence | null; writes: WriteImpact | null; storage: Storage | null; checks: Check[] | null; workload: Workload | null; created_at: string;
}
export interface Grave extends Candidate { query_title: string; original_sql: string }
export interface Thresholds { min_speedup: number; min_saving_ms: number; max_write_regression_pct: number; max_storage_overhead_pct: number; max_storage_mb: number }
export interface Budget { max_candidates: number; max_rounds: number; warmup_runs: number; min_runs: number; max_runs: number; measure_seconds: number; statement_timeout_s: number }
export type RunStatus = "queued" | "running" | "completed" | "failed" | "cancelling" | "cancelled";
export interface Summary {
  id: string; connection_id: string; root_id: string; parent_id: string | null; version: number; title: string; sql: string; source: string; mode: string; status: RunStatus; stage: string;
  error: { code: string; message: string } | null; decision: string | null; created_at: string; started_at: string | null; finished_at: string | null; baseline_ms: number | null; winner: string | null;
  speedup: number | null; candidates: number; rejected: number;
}
export interface Recommendation { winner_id: string | null; headline: string; summary: string; implementation?: string; rollback?: string; speedup?: number; narrated_by: string; alternatives: { id: string; title: string; why: string; status: string }[] }
export interface Investigation extends Summary {
  config: { thresholds: Thresholds; budget: Budget }; baseline: Series | null; plan: Plan | null; findings: Finding[] | null; recommendation: Recommendation | null;
  usage: { input_tokens: number; output_tokens: number; cost_usd: number | null; calls: number } | null; decision_note: string | null; decided_at: string | null; formatted_sql: string; items: Candidate[];
}
export interface TraceEvent { id: number; stream: string; ts: string; agent: string; kind: string; title: string; detail: string | null; data: Record<string, unknown> | null }
export interface Tick { kind: "tick"; stream: string; data: Record<string, number | string> }
export interface Connection { id: string; name: string; host: string; port: number; dbname: string; username: string; sslmode: string; is_demo: boolean; snapshot_status: string; snapshot_error: string | null; snapshot_at: string | null; snapshot_bytes: number | null; schema_fingerprint: string | null }
export interface Catalog {
  server_version: string; database_bytes: number; fingerprint: string;
  tables: Record<string, { name: string; rows: number; bytes: number; columns: { name: string; type: string; nullable: boolean; null_frac: number | null; n_distinct: number | null }[]; indexes: { name: string; definition: string; columns: string[]; unique: boolean; primary: boolean; bytes: number }[]; foreign_keys: { name: string; columns: string[]; ref_table: string }[] }>;
}
export interface Sample { key: string; title: string; category: string; sql: string; trap: string | null }
export interface Overview {
  analyzed: number; improved: number; median_speedup: number | null; saved_ms_per_run: number; prevented: number; prevented_by_reason: Record<string, number>; active: number; candidates: number; recent: Summary[];
  latency: { at: string; title: string; investigation_id: string; baseline_ms: number; optimized_ms: number }[]; bottlenecks: { code: string; queries: number }[];
}
export interface Memory { id: string; investigation_id: string; candidate_id: string; normalized_sql: string; tables: string[]; bottlenecks: string[]; strategy: string; outcome: string; rejection: string | null; speedup: number | null; lesson: string; created_at: string; similarity: number | null }
export interface Strategy { strategy: string; tried: number; accepted: number; success_rate: number; median_speedup: number | null; top_rejection: string | null }
export interface Lap { lap: number; ms: number; at: number; rows: number; buffers: number }
export type Side = "original" | "optimized";
export interface Race { id: string; investigation_id: string; candidate_id: string; status: string; laps: number; title: string | null; error: string | null; created_at: string; result: { laps: Record<Side, Lap[]>; total_ms: Record<Side, number>; winner: Side; speedup: number; sql: Record<Side, string>; verified: { speedup: number; baseline_ms: number; candidate_ms: number } } | null }
export interface BenchSummary {
  queries: number; eligible: number; failed: number; improved: number; unchanged: number; median_speedup_all: number | null; median_speedup_improved: number | null; geomean_speedup_all: number | null; candidates: number; accepted: number;
  acceptance_rate: number; rejections: Record<string, number>; correctness_failures: number; write_regressions: number; storage_rejections: number; unsafe_or_incorrect: number; winner_index_bytes: number; seconds: number;
  input_tokens: number; output_tokens: number; cost_usd: number; naive: { source: string | null; outcomes: Record<string, number>; median_speedup_all: number | null; index_bytes: number };
}
export interface BenchResult { query_key: string; title: string; category: string; trap: string | null; investigation_id: string | null; outcome: string; baseline_ms: number | null; optimized_ms: number | null; speedup: number | null; strategy: string | null; naive: { outcome: string; speedup?: number; reason?: string; ddl?: string[]; sql?: string } | null; seconds: number | null }
export interface Benchmark { id: string; status: string; mode: string; total: number; done: number; error: string | null; created_at: string; finished_at: string | null; config: Record<string, unknown>; summary: BenchSummary | null; environment: { cpu: string; cores: number; memory_gb: number; os: string; postgres: Record<string, string>; dataset_bytes: number; rows: Record<string, number>; seed: number; cache: string } | null; results?: BenchResult[] }
export interface Settings { mode: "deterministic" | "ai"; thresholds: Thresholds; budget: Budget; llm: { provider: "anthropic" | "openai" | "gemini"; model: string; base_url: string | null; input_price_per_mtok: number | null; output_price_per_mtok: number | null } }
export interface SettingsOut { settings: Settings; keys: Record<string, string | null>; dataset_admin: boolean }
export interface ConnectionTest { server_version: string; bytes: number; tables: number; warnings: string[] }

export class ApiError extends Error {
  constructor(message: string, readonly code: string, readonly status: number) { super(message); }
}

export async function api<T>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, { method: init?.method ?? "GET", headers: init?.body !== undefined ? { "content-type": "application/json" } : undefined, body: init?.body !== undefined ? JSON.stringify(init.body) : undefined });
  } catch {
    throw new ApiError("The server cannot be reached", "network", 0);
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(data?.error?.message ?? `Request failed with status ${res.status}`, data?.error?.code ?? "unknown", res.status);
  return data as T;
}
export const post = <T,>(path: string, body: unknown = {}) => api<T>(path, { method: "POST", body });
export const isActive = (s: string | undefined) => s === "queued" || s === "running" || s === "cancelling";
