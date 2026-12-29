"use client";

import { useQuery } from "@tanstack/react-query";
import { Activity, Brain, Database, FlaskConical, Gauge, History, Moon, Search, Skull, SquareTerminal, Sun, Timer } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { useEffect, useState } from "react";
import { api, isActive, type SettingsOut, type Summary } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Badge, Dialog, Input, Tip } from "./ui/primitives";

const NAV = [
  { href: "/", label: "Overview", icon: Gauge },
  { href: "/studio", label: "Query Studio", icon: SquareTerminal },
  { href: "/investigations", label: "Investigations", icon: Activity },
  { href: "/race", label: "Query Race", icon: Timer },
  { href: "/graveyard", label: "The Graveyard", icon: Skull },
  { href: "/history", label: "Time Machine", icon: History },
  { href: "/memory", label: "Optimization Memory", icon: Brain },
  { href: "/benchmark", label: "Benchmark Lab", icon: FlaskConical },
  { href: "/settings", label: "Connections & Settings", icon: Database },
];

export function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const { resolvedTheme, setTheme } = useTheme();
  const [open, setOpen] = useState(false);
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api<SettingsOut>("/settings") });
  const running = useQuery({ queryKey: ["investigations", "nav"], queryFn: () => api<Summary[]>("/investigations?limit=20"), refetchInterval: 5000 });
  const active = running.data?.filter((i) => isActive(i.status)).length ?? 0;
  const ai = settings.data?.settings.mode === "ai";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setOpen((v) => !v); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="flex h-dvh">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded-md focus:bg-panel focus:px-3 focus:py-2">Skip to content</a>
      <nav aria-label="Main" className="flex w-14 shrink-0 flex-col border-r bg-panel lg:w-56">
        <Link href="/" className="flex h-12 items-center gap-2.5 px-4" aria-label="ProvenQuery, overview">
          <Mark /><span className="hidden text-sm font-semibold lg:block">ProvenQuery</span>
        </Link>
        <button onClick={() => setOpen(true)} aria-label="Search and commands" className="mx-2 mb-2 flex h-8 items-center gap-2 rounded-md border px-2.5 text-xs text-ink-3 hover:bg-raised">
          <Search className="size-3.5 shrink-0" /><span className="hidden flex-1 text-left lg:block">Go to</span><kbd className="hidden font-sans lg:block">Ctrl K</kbd>
        </button>
        <ul className="flex flex-1 flex-col gap-0.5 overflow-y-auto px-2">
          {NAV.map(({ href, label, icon: Icon }) => {
            const on = href === "/" ? path === "/" : path.startsWith(href);
            return (
              <li key={href}>
                <Link href={href} aria-label={label} aria-current={on ? "page" : undefined} className={cn("flex h-8 items-center gap-2.5 rounded-md px-2.5 text-ink-2 transition-colors hover:bg-raised hover:text-ink", on && "bg-raised font-medium text-ink")}>
                  <Icon className={cn("size-4 shrink-0", on ? "text-accent" : "text-ink-3")} aria-hidden />
                  <span className="hidden flex-1 truncate lg:block">{label}</span>
                  {href === "/investigations" && active > 0 && <Badge tone="accent" className="hidden lg:inline-flex">{active}</Badge>}
                </Link>
              </li>
            );
          })}
        </ul>
        <div className="flex flex-col items-center gap-2 border-t p-2 lg:flex-row lg:justify-between lg:px-3">
          <Tip text={ai ? `Rules plus ${settings.data?.settings.llm.model}. Every candidate is still measured and audited.` : "Rule engine only. No language model is called and no API key is needed."}>
            <Link href="/settings"><Badge tone={ai ? "accent" : "neutral"}><span className="lg:hidden">{ai ? "AI" : "Det"}</span><span className="hidden lg:inline">{ai ? "AI mode" : "Deterministic mode"}</span></Badge></Link>
          </Tip>
          <button aria-label="Switch between light and dark" onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")} className="rounded-md p-1.5 text-ink-3 hover:bg-raised hover:text-ink">
            <Sun className="hidden size-4 dark:block" /><Moon className="size-4 dark:hidden" />
          </button>
        </div>
      </nav>
      <main id="main" className="min-w-0 flex-1 overflow-y-auto">{children}</main>
      <Commands open={open} setOpen={setOpen} />
    </div>
  );
}

const Mark = () => (
  <svg viewBox="0 0 20 20" className="size-5 shrink-0" aria-hidden>
    <path d="M10 4v5M10 9 5 15M10 9l5 6" stroke="var(--line-strong)" strokeWidth="2" fill="none" />
    <circle cx="10" cy="4" r="2.6" fill="var(--accent)" /><circle cx="5" cy="15.5" r="2.4" fill="var(--ink-3)" /><circle cx="15" cy="15.5" r="2.4" fill="var(--good)" />
  </svg>
);

function Commands({ open, setOpen }: { open: boolean; setOpen: (v: boolean) => void }) {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [at, setAt] = useState(0);
  const recent = useQuery({ queryKey: ["investigations", "commands"], queryFn: () => api<Summary[]>("/investigations?limit=60"), enabled: open });
  const items = [
    ...NAV.map((n) => ({ key: n.href, label: n.label, group: "Page", href: n.href })),
    ...(recent.data ?? []).map((i) => ({ key: i.id, label: i.title, group: `Version ${i.version}, ${i.status}`, href: i.status === "completed" ? `/investigations/${i.id}/results` : `/investigations/${i.id}` })),
  ].filter((i) => i.label.toLowerCase().includes(q.toLowerCase())).slice(0, 12);
  const go = (href: string) => { setOpen(false); setQ(""); setAt(0); router.push(href); };
  return (
    <Dialog open={open} onOpenChange={setOpen} title="Go to" description="Pages and past investigations">
      <div className="p-3">
        <Input autoFocus placeholder="Type to filter" aria-label="Filter" value={q} onChange={(e) => { setQ(e.target.value); setAt(0); }}
          onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); setAt(Math.min(at + 1, items.length - 1)); } else if (e.key === "ArrowUp") { e.preventDefault(); setAt(Math.max(at - 1, 0)); } else if (e.key === "Enter" && items[at]) go(items[at].href); }} />
        <ul className="mt-2">
          {items.map((i, n) => <li key={i.key}><button onClick={() => go(i.href)} onMouseEnter={() => setAt(n)} className={cn("flex h-8 w-full items-center justify-between gap-3 rounded-md px-2.5 text-left", n === at && "bg-raised")}><span className="truncate">{i.label}</span><span className="shrink-0 text-xs text-ink-3">{i.group}</span></button></li>)}
          {items.length === 0 && <li className="px-2.5 py-4 text-ink-3">Nothing matches.</li>}
        </ul>
      </div>
    </Dialog>
  );
}

export function Page({ title, description, actions, children, wide }: { title: React.ReactNode; description?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; wide?: boolean }) {
  return (
    <div className={cn("mx-auto px-5 py-5 lg:px-8", wide ? "max-w-[1700px]" : "max-w-[1280px]")}>
      <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0"><h1 className="text-lg font-semibold tracking-tight">{title}</h1>{description && <p className="max-w-2xl text-ink-3">{description}</p>}</div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </header>
      {children}
    </div>
  );
}
