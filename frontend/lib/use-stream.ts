"use client";

import { useEffect, useRef, useState } from "react";
import type { Tick, TraceEvent } from "./api";

/** Follows a server-sent event stream. The browser reconnects by itself and resumes from the last event id. */
export function useStream(stream: string | null, handlers: { onEvent?: (e: TraceEvent) => void; onTick?: (t: Tick["data"]) => void } = {}) {
  const [state, setState] = useState<{ stream: string | null; events: TraceEvent[]; connected: boolean }>({ stream, events: [], connected: false });
  const latest = useRef(handlers);
  useEffect(() => { latest.current = handlers; });

  useEffect(() => {
    if (!stream) return;
    const source = new EventSource(`/api/streams/${stream}/live`);
    const seen = new Set<number>();
    const update = (fn: (events: TraceEvent[]) => TraceEvent[], connected: boolean) =>
      setState((s) => ({ stream, events: fn(s.stream === stream ? s.events : []), connected }));
    source.onopen = () => update((e) => e, true);
    source.onerror = () => update((e) => e, false);
    source.onmessage = (m) => {
      const data = JSON.parse(m.data) as TraceEvent | Tick;
      if (data.kind === "tick") return latest.current.onTick?.((data as Tick).data);
      const event = data as TraceEvent;
      if (seen.has(event.id)) return;
      seen.add(event.id);
      update((e) => [...e, event], true);
      latest.current.onEvent?.(event);
    };
    return () => source.close();
  }, [stream]);

  return state.stream === stream ? state : { stream, events: [], connected: false };
}
