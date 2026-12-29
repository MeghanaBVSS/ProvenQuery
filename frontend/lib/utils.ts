import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs));

export function ms(v: number | null | undefined): string {
  if (v == null) return "–";
  if (v >= 1000) return `${(v / 1000).toFixed(2)} s`;
  if (v >= 100) return `${v.toFixed(0)} ms`;
  if (v >= 1) return `${v.toFixed(1)} ms`;
  return `${v.toFixed(3)} ms`;
}

export function speed(v: number | null | undefined): string {
  if (v == null) return "–";
  return `${v >= 100 ? Math.round(v).toLocaleString("en-US") : v >= 10 ? v.toFixed(1) : v.toFixed(2)}x`;
}

export function bytes(v: number | null | undefined): string {
  if (v == null) return "–";
  if (v >= 1 << 30) return `${(v / (1 << 30)).toFixed(2)} GB`;
  if (v >= 1 << 20) return `${(v / (1 << 20)).toFixed(1)} MB`;
  if (v >= 1024) return `${(v / 1024).toFixed(0)} kB`;
  return `${v} B`;
}

export const int = (v: number | null | undefined) => (v == null ? "–" : Math.round(v).toLocaleString("en-US"));
export const pct = (v: number | null | undefined, sign = true) => (v == null ? "–" : `${sign && v > 0 ? "+" : ""}${v.toFixed(0)}%`);

export function ago(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

const NAMES: Record<string, string> = {
  btree_index: "B-tree index", or_to_union_all: "OR to UNION ALL", or_to_union: "OR to UNION", union_to_union_all: "UNION to UNION ALL", not_in_to_not_exists: "NOT IN to NOT EXISTS",
  count_to_exists: "COUNT to EXISTS", having_to_where: "HAVING to WHERE", inline_cte: "Inline CTE", bitmap_or_indexes: "Bitmap OR indexes", timeout: "Timed out", llm: "AI",
  probe_counterexample: "Probe counterexample", sql_safety: "SQL safety", top_n: "Top N", non_sargable: "Non-sargable",
};
export function label(code: string | null | undefined): string {
  if (!code) return "–";
  return code.split("+").map((c, i) => { const t = NAMES[c] ?? c.replace(/_/g, " "); return i === 0 ? t.charAt(0).toUpperCase() + t.slice(1) : t; }).join(" + ");
}
