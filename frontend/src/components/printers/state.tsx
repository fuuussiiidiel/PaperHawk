import { CircleCheck, CircleHelp, CircleOff, CircleX, Moon, ShieldAlert, TriangleAlert, WifiOff } from "lucide-react"

import { cn } from "@/lib/utils"
import type { PrinterState } from "@/lib/types"

export const STATE_META: Record<PrinterState, { label: string; dot: string; badge: string; icon: typeof CircleCheck }> = {
  ok: {
    label: "Bereit",
    dot: "bg-success",
    badge: "bg-success/12 text-success border-success/25",
    icon: CircleCheck,
  },
  warning: {
    label: "Warnung",
    dot: "bg-warning",
    badge: "bg-warning/15 text-amber-700 dark:text-warning border-warning/30",
    icon: TriangleAlert,
  },
  error: {
    label: "Fehler",
    dot: "bg-destructive",
    badge: "bg-destructive/12 text-destructive border-destructive/25",
    icon: CircleX,
  },
  offline: {
    label: "Offline",
    dot: "bg-destructive",
    badge: "bg-destructive/12 text-destructive border-destructive/25",
    icon: WifiOff,
  },
  sleeping: {
    label: "Energiesparmodus",
    dot: "bg-sky-500",
    badge: "bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/25",
    icon: Moon,
  },
  no_access: {
    label: "Kein Zugriff",
    dot: "bg-destructive",
    badge: "bg-destructive/12 text-destructive border-destructive/25",
    icon: ShieldAlert,
  },
  unknown: {
    label: "Unbekannt",
    dot: "bg-muted-foreground/50",
    badge: "bg-muted text-muted-foreground border-border",
    icon: CircleHelp,
  },
  disabled: {
    label: "Pausiert",
    dot: "bg-muted-foreground/40",
    badge: "bg-muted text-muted-foreground border-border",
    icon: CircleOff,
  },
}

export function StateBadge({ state, className }: { state: PrinterState; className?: string }) {
  const meta = STATE_META[state] ?? STATE_META.unknown
  const Icon = meta.icon
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        meta.badge,
        className,
      )}
    >
      <Icon className="size-3.5" />
      {meta.label}
    </span>
  )
}

export function StateDot({ state, className }: { state: PrinterState; className?: string }) {
  const meta = STATE_META[state] ?? STATE_META.unknown
  return (
    <span className={cn("relative inline-flex size-2.5", className)}>
      {(state === "error" || state === "offline" || state === "no_access") && (
        <span className={cn("absolute inline-flex size-full animate-ping rounded-full opacity-50", meta.dot)} />
      )}
      <span className={cn("relative inline-flex size-2.5 rounded-full", meta.dot)} />
    </span>
  )
}
