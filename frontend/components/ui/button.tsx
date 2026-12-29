import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const styles = cva("inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-md font-medium transition-colors disabled:opacity-45 [&_svg]:size-3.5 [&_svg]:shrink-0", {
  variants: {
    variant: {
      primary: "bg-accent text-accent-ink hover:brightness-110",
      outline: "border border-line-strong bg-panel text-ink hover:bg-raised",
      ghost: "text-ink-2 hover:bg-raised hover:text-ink",
      danger: "border border-line-strong bg-panel text-bad hover:bg-bad-soft",
    },
    size: { sm: "h-7 px-2.5 text-xs", md: "h-8 px-3 text-[13px]", lg: "h-10 px-5 text-sm", icon: "size-7" },
  },
  defaultVariants: { variant: "outline", size: "md" },
});

export function Button({ className, variant, size, asChild, ...props }: ComponentProps<"button"> & VariantProps<typeof styles> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "button";
  return <Comp className={cn(styles({ variant, size }), className)} {...(asChild ? {} : { type: "button" as const })} {...props} />;
}
