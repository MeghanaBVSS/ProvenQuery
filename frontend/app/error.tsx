"use client";

import { Failure } from "@/components/ui/primitives";

export default function ErrorPage({ error, reset }: { error: Error; reset: () => void }) {
  return <div className="p-6"><Failure error={error} retry={reset} /></div>;
}
