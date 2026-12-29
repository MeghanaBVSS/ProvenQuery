"use client";

import * as DialogP from "@radix-ui/react-dialog";
import * as SelectP from "@radix-ui/react-select";
import * as TabsP from "@radix-ui/react-tabs";
import * as TooltipP from "@radix-ui/react-tooltip";
import { AlertTriangle, Check, ChevronDown, Inbox, X } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/utils";

export type Tone = "neutral" | "accent" | "good" | "warn" | "bad";
const TONES: Record<Tone, string> = {
  neutral: "bg-raised text-ink-2", accent: "bg-accent-soft text-accent", good: "bg-good-soft text-good", warn: "bg-warn-soft text-warn", bad: "bg-bad-soft text-bad",
};
export const Badge = ({ tone = "neutral", className, ...p }: ComponentProps<"span"> & { tone?: Tone }) => (
  <span className={cn("inline-flex h-5 shrink-0 items-center gap-1 whitespace-nowrap rounded-sm px-1.5 text-[11px] font-medium [&_svg]:size-3", TONES[tone], className)} {...p} />
);

export const Panel = ({ className, ...p }: ComponentProps<"section">) => <section className={cn("min-w-0 rounded-lg border bg-panel", className)} {...p} />;
export function PanelHead({ title, hint, children, className }: { title: ReactNode; hint?: ReactNode; children?: ReactNode; className?: string }) {
  return (
    <header className={cn("flex min-h-11 flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2", className)}>
      <h2 className="text-[13px] font-semibold">{title}</h2>
      {hint && <span className="text-xs text-ink-3">{hint}</span>}
      {children && <div className="ml-auto flex items-center gap-2">{children}</div>}
    </header>
  );
}

export const Tabs = TabsP.Root;
export const TabsList = ({ className, ...p }: ComponentProps<typeof TabsP.List>) => <TabsP.List className={cn("flex gap-5 overflow-x-auto border-b", className)} {...p} />;
export const TabsTrigger = ({ className, ...p }: ComponentProps<typeof TabsP.Trigger>) => (
  <TabsP.Trigger className={cn("-mb-px h-9 whitespace-nowrap border-b-2 border-transparent text-[13px] text-ink-3 transition-colors hover:text-ink data-[state=active]:border-accent data-[state=active]:text-ink", className)} {...p} />
);
export const TabsContent = TabsP.Content;

export function Select({ value, onChange, options, label, className, disabled, placeholder }: { value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; label: string; className?: string; disabled?: boolean; placeholder?: string }) {
  return (
    <SelectP.Root value={value} onValueChange={onChange} disabled={disabled}>
      <SelectP.Trigger aria-label={label} className={cn("inline-flex h-8 min-w-0 items-center justify-between gap-2 rounded-md border border-line-strong bg-panel px-2.5 text-[13px] hover:bg-raised disabled:opacity-45", className)}>
        <span className="truncate"><SelectP.Value placeholder={placeholder} /></span>
        <SelectP.Icon><ChevronDown className="size-3.5 text-ink-3" /></SelectP.Icon>
      </SelectP.Trigger>
      <SelectP.Portal>
        <SelectP.Content position="popper" sideOffset={4} className="z-50 max-h-80 min-w-(--radix-select-trigger-width) overflow-hidden rounded-md border border-line-strong bg-panel shadow-lg">
          <SelectP.Viewport className="p-1">
            {options.map((o) => (
              <SelectP.Item key={o.value} value={o.value} className="flex h-7 cursor-pointer items-center justify-between gap-4 rounded-sm px-2 text-[13px] outline-none data-[highlighted]:bg-raised">
                <SelectP.ItemText>{o.label}</SelectP.ItemText>
                <SelectP.ItemIndicator><Check className="size-3.5 text-accent" /></SelectP.ItemIndicator>
              </SelectP.Item>
            ))}
          </SelectP.Viewport>
        </SelectP.Content>
      </SelectP.Portal>
    </SelectP.Root>
  );
}

export function Dialog({ open, onOpenChange, title, description, children, wide }: { open: boolean; onOpenChange: (v: boolean) => void; title: string; description?: string; children: ReactNode; wide?: boolean }) {
  return (
    <DialogP.Root open={open} onOpenChange={onOpenChange}>
      <DialogP.Portal>
        <DialogP.Overlay className="fixed inset-0 z-40 bg-black/50" />
        <DialogP.Content className={cn("fixed left-1/2 top-[10vh] z-50 max-h-[80vh] w-[calc(100vw-2rem)] -translate-x-1/2 overflow-auto rounded-lg border border-line-strong bg-panel shadow-xl", wide ? "max-w-3xl" : "max-w-lg")}>
          <div className="flex items-start justify-between gap-4 border-b px-4 py-3">
            <div>
              <DialogP.Title className="text-sm font-semibold">{title}</DialogP.Title>
              <DialogP.Description className={description ? "text-xs text-ink-3" : "sr-only"}>{description ?? title}</DialogP.Description>
            </div>
            <DialogP.Close aria-label="Close" className="rounded-sm p-1 text-ink-3 hover:bg-raised hover:text-ink"><X className="size-4" /></DialogP.Close>
          </div>
          {children}
        </DialogP.Content>
      </DialogP.Portal>
    </DialogP.Root>
  );
}

export const TooltipProvider = TooltipP.Provider;
export function Tip({ text, children }: { text: ReactNode; children: ReactNode }) {
  return (
    <TooltipP.Root>
      <TooltipP.Trigger asChild>{children}</TooltipP.Trigger>
      <TooltipP.Portal>
        <TooltipP.Content sideOffset={5} className="z-50 max-w-72 rounded-md border border-line-strong bg-raised px-2.5 py-1.5 text-xs text-ink shadow-lg">{text}</TooltipP.Content>
      </TooltipP.Portal>
    </TooltipP.Root>
  );
}

export const Input = ({ className, ...p }: ComponentProps<"input">) => (
  <input className={cn("h-8 w-full min-w-0 rounded-md border border-line-strong bg-panel px-2.5 text-[13px] placeholder:text-ink-3", className)} {...p} />
);
export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs font-medium text-ink-2">{label}</span>
      {children}
      {hint && <span className="text-xs text-ink-3">{hint}</span>}
    </label>
  );
}
export function NumberField({ label, hint, value, onChange, min, max, step = 1, unit }: { label: string; hint?: string; value: number; onChange: (v: number) => void; min: number; max: number; step?: number; unit?: string }) {
  return (
    <Field label={unit ? `${label} (${unit})` : label} hint={hint}>
      <Input key={value} type="number" inputMode="decimal" defaultValue={value} min={min} max={max} step={step} className="tnum font-mono"
        onBlur={(e) => { const v = Number(e.target.value); const next = Number.isFinite(v) && e.target.value !== "" ? Math.min(max, Math.max(min, v)) : value; e.target.value = String(next); if (next !== value) onChange(next); }} />
    </Field>
  );
}

export const Skeleton = ({ className }: { className?: string }) => <div aria-hidden className={cn("animate-pulse rounded-md bg-raised", className)} />;
export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-12 text-center">
      <Inbox className="size-5 text-ink-3" aria-hidden />
      <p className="font-medium">{title}</p>
      {children && <p className="max-w-md text-ink-3">{children}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}
export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <div role="alert" className="flex items-start gap-3 rounded-lg border bg-bad-soft px-4 py-3 text-bad">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1 break-words">{error instanceof Error ? error.message : "Something went wrong"}</div>
      {retry && <button onClick={retry} className="shrink-0 font-medium underline underline-offset-2">Try again</button>}
    </div>
  );
}
