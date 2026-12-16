import { CircleCheck, CircleHelp, CircleX, Clock } from "lucide-react"

import { cn } from "@/lib/utils"
import type { CheckStatus, PrinterSecurity, Severity } from "@/lib/types"

export const SEVERITY_LABEL: Record<Severity, string> = { high: "hoch", medium: "mittel", low: "niedrig" }

export function SeverityBadge({ severity }: { severity: Severity }) {
  return (
    <span
      className={cn(
        "inline-flex rounded-full border px-1.5 py-0 text-[11px] font-medium",
        severity === "high" && "border-destructive/30 bg-destructive/10 text-destructive",
        severity === "medium" && "border-warning/40 bg-warning/12 text-amber-800 dark:text-warning",
        severity === "low" && "border-border bg-muted text-muted-foreground",
      )}
    >
      {SEVERITY_LABEL[severity]}
    </span>
  )
}

const STATUS_META: Record<CheckStatus, { label: string; icon: typeof CircleCheck; className: string }> = {
  pass: { label: "erfüllt", icon: CircleCheck, className: "text-success" },
  fail: { label: "Verstoß", icon: CircleX, className: "text-destructive" },
  unknown: { label: "nicht prüfbar", icon: CircleHelp, className: "text-muted-foreground" },
  pending: { label: "noch nicht geprüft", icon: Clock, className: "text-muted-foreground" },
}

export function StatusIcon({ status, withLabel = false }: { status: CheckStatus; withLabel?: boolean }) {
  const meta = STATUS_META[status]
  const Icon = meta.icon
  return (
    <span className={cn("inline-flex items-center gap-1 text-sm", meta.className)} title={meta.label}>
      <Icon className="size-4 shrink-0" />
      {withLabel && meta.label}
    </span>
  )
}

export const SOURCE_LABEL: Record<PrinterSecurity["source"], string> = {
  printer: "am Drucker",
  site: "vom Standort",
  customer: "vom Kunden",
  global: "global",
  none: "keine Richtlinie",
}
