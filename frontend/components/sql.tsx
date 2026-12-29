"use client";

import type { editor as MonacoEditor, Position } from "monaco-editor";
import { DiffEditor, Editor, loader, type Monaco } from "@monaco-editor/react";
import { Check, Copy } from "lucide-react";
import { useTheme } from "next-themes";
import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "./ui/button";
import { Skeleton } from "./ui/primitives";

loader.config({ paths: { vs: "/monaco/vs" } });

const TOKEN = /(--[^\n]*)|('(?:[^']|'')*')|\b(\d+(?:\.\d+)?)\b|\b(select|distinct|from|where|and|or|not|in|exists|is|null|join|left|right|inner|outer|cross|lateral|on|group|by|order|having|limit|offset|as|with|materialized|union|all|case|when|then|else|end|over|partition|asc|desc|nulls|first|last|between|like|ilike|interval|cast|extract|create|index|include|concurrently|if|using|drop|set|analyze|extension|true|false|coalesce|count|sum|avg|min|max|row_number|filter)\b/gi;

/** Light read-only highlighting. The editor itself is reserved for places where people type. */
export function Sql({ code, className, copy = true }: { code: string; className?: string; copy?: boolean }) {
  const parts = useMemo(() => {
    const out: React.ReactNode[] = [];
    let last = 0;
    for (const m of code.matchAll(TOKEN)) {
      if (m.index > last) out.push(code.slice(last, m.index));
      out.push(<span key={m.index} className={m[1] ? "sql-c" : m[2] ? "sql-s" : m[3] ? "sql-n" : "sql-k"}>{m[0]}</span>);
      last = m.index + m[0].length;
    }
    out.push(code.slice(last));
    return out;
  }, [code]);
  return (
    <div className={cn("group relative min-w-0 rounded-md border bg-bg", className)}>
      <pre className="max-h-[inherit] overflow-auto whitespace-pre-wrap break-words p-3 font-mono text-xs leading-relaxed" tabIndex={0}>{parts}</pre>
      {copy && <CopyButton text={code} className="absolute right-1.5 top-1.5 opacity-0 focus-visible:opacity-100 group-hover:opacity-100" />}
    </div>
  );
}

export function CopyButton({ text, className, label }: { text: string; className?: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <Button variant={label ? "outline" : "ghost"} size={label ? "sm" : "icon"} className={className} aria-label={label ?? "Copy SQL"}
      onClick={async () => { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); }}>
      {done ? <Check /> : <Copy />}{label && (done ? "Copied" : label)}
    </Button>
  );
}

function theme(monaco: Monaco) {
  const rules = (accent: string, good: string, warn: string, muted: string) => [
    { token: "keyword", foreground: accent }, { token: "predefined", foreground: accent }, { token: "operator.sql", foreground: accent }, { token: "string", foreground: good }, { token: "string.sql", foreground: good }, { token: "predefined.sql", foreground: accent }, { token: "number", foreground: warn }, { token: "comment", foreground: muted },
  ];
  monaco.editor.defineTheme("qp-dark", { base: "vs-dark", inherit: true, rules: rules("9180f8", "45c48f", "dca644", "868d99"), colors: { "editor.background": "#131417", "editorGutter.background": "#131417", "editor.lineHighlightBackground": "#1b1d21", "editorLineNumber.foreground": "#565c68", "diffEditor.insertedTextBackground": "#45c48f22", "diffEditor.removedTextBackground": "#ee6d6922" } });
  monaco.editor.defineTheme("qp-light", { base: "vs", inherit: true, rules: rules("5a44d8", "0b7450", "8a5a00", "656b78"), colors: { "editor.background": "#ffffff", "editor.lineHighlightBackground": "#f6f6f7" } });
}

const OPTIONS = { minimap: { enabled: false }, fontSize: 13, fontFamily: "var(--font-geist-mono), monospace", lineHeight: 20, scrollBeyondLastLine: false, automaticLayout: true, padding: { top: 10, bottom: 10 }, renderLineHighlight: "line", overviewRulerLanes: 0, tabSize: 2, fixedOverflowWidgets: true, wordWrap: "on" } as const;

export function SqlEditor({ value, onChange, onRun, height = "100%", tables }: { value: string; onChange: (v: string) => void; onRun?: () => void; height?: string; tables?: Record<string, string[]> }) {
  const { resolvedTheme } = useTheme();
  const run = useRef(onRun);
  useEffect(() => { run.current = onRun; });
  const words = useRef(tables);
  return (
    <Editor height={height} language="pgsql" theme={resolvedTheme === "light" ? "qp-light" : "qp-dark"} value={value} loading={<Skeleton className="h-full w-full" />}
      beforeMount={theme} onChange={(v) => onChange(v ?? "")}
      options={{ ...OPTIONS, ariaLabel: "SQL editor" }}
      onMount={(editor, monaco) => {
        editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => run.current?.());
        const provider = monaco.languages.registerCompletionItemProvider("pgsql", {
          provideCompletionItems: (model: MonacoEditor.ITextModel, position: Position) => {
            const w = model.getWordUntilPosition(position);
            const range = { startLineNumber: position.lineNumber, endLineNumber: position.lineNumber, startColumn: w.startColumn, endColumn: w.endColumn };
            const all = Object.entries(words.current ?? {});
            return { suggestions: [
              ...all.map(([t]) => ({ label: t, kind: monaco.languages.CompletionItemKind.Struct, insertText: t, detail: "table", range })),
              ...all.flatMap(([t, cols]) => cols.map((c) => ({ label: { label: c, description: t }, kind: monaco.languages.CompletionItemKind.Field, insertText: c, range }))),
            ] };
          },
        });
        editor.onDidDispose(() => provider.dispose());
      }}
      key={tables ? "with-schema" : "plain"}
    />
  );
}

export function SqlDiff({ before, after }: { before: string; after: string }) {
  const { resolvedTheme } = useTheme();
  // The wrapper disposes the models before the widget lets go of them, which Monaco reports as an error.
  const models = useRef<MonacoEditor.ITextModel[]>([]);
  useEffect(() => () => { const old = models.current; setTimeout(() => old.forEach((m) => m.dispose())); }, []);
  const lines = Math.max(before.split("\n").length, after.split("\n").length);
  return (
    <div className="overflow-hidden rounded-md border">
      <DiffEditor height={Math.min(520, lines * 20 + 28)} language="pgsql" keepCurrentOriginalModel keepCurrentModifiedModel onMount={(e) => { const m = e.getModel(); if (m) models.current = [m.original, m.modified]; }} original={before} modified={after} theme={resolvedTheme === "light" ? "qp-light" : "qp-dark"} beforeMount={theme}
        options={{ ...OPTIONS, readOnly: true, renderSideBySide: true, renderOverviewRuler: false, originalEditable: false, hideUnchangedRegions: { enabled: false } }} />
    </div>
  );
}
