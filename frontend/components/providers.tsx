"use client";

import { MutationCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "framer-motion";
import { ThemeProvider } from "next-themes";
import { useState } from "react";
import { toast, Toaster } from "sonner";
import { ApiError } from "@/lib/api";
import { TooltipProvider } from "./ui/primitives";

export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(() => new QueryClient({
    defaultOptions: { queries: { staleTime: 3000, retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status >= 400 && e.status < 500) } },
    mutationCache: new MutationCache({ onError: (e) => { toast.error(e.message); } }),
  }));
  return (
    <ThemeProvider attribute="class" defaultTheme="dark" enableSystem={false}>
      <QueryClientProvider client={client}>
        <MotionConfig reducedMotion="user"><TooltipProvider delayDuration={150}>{children}</TooltipProvider></MotionConfig>
        <Toaster position="bottom-right" toastOptions={{ classNames: { toast: "!bg-raised !border-line-strong !text-ink !rounded-md !font-sans" } }} />
      </QueryClientProvider>
    </ThemeProvider>
  );
}
