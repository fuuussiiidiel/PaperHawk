import { ArrowUpCircle, CircleCheck, CircleHelp, Info } from "lucide-react"

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import type { FirmwareStatus } from "@/lib/types"
import { cn } from "@/lib/utils"

export const FIRMWARE_META: Record<FirmwareStatus, { label: string; className: string; icon: typeof CircleCheck }> = {
  current: { label: "aktuell", className: "text-success", icon: CircleCheck },
  outdated: { label: "Update verfügbar", className: "text-amber-600 dark:text-warning", icon: ArrowUpCircle },
  newer: { label: "neuer als Referenz", className: "text-sky-600 dark:text-sky-400", icon: Info },
  different: { label: "weicht ab", className: "text-amber-600 dark:text-warning", icon: Info },
  unknown: { label: "nicht auslesbar", className: "text-muted-foreground", icon: CircleHelp },
  no_reference: { label: "keine Referenz", className: "text-muted-foreground", icon: CircleHelp },
}

const HINT: Record<FirmwareStatus, (target: string | null) => string> = {
  current: () => "Entspricht der hinterlegten neuesten Version.",
  outdated: (t) => `Neuere Firmware verfügbar: ${t}`,
  newer: (t) => `Installiert ist neuer als die Referenz ${t} – Referenz aktualisieren?`,
  different: (t) => `Weicht von der Referenz ${t} ab.`,
  unknown: () => "Der Drucker liefert keine Firmware-Version.",
  no_reference: () => "Für dieses Modell ist keine Referenz hinterlegt (Verwaltung → Firmware).",
}

/** Kompakte Anzeige: nur bei relevanten Zuständen (Update, abweichend, neuer). */
export function FirmwareHint({
  status,
  target,
  className,
}: {
  status: FirmwareStatus
  target: string | null
  className?: string
}) {
  if (status === "no_reference" || status === "unknown") return null
  const meta = FIRMWARE_META[status]
  const Icon = meta.icon
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className={cn("relative z-10 inline-flex shrink-0 items-center", meta.className, className)}>
          <Icon className="size-3.5" aria-label={meta.label} />
        </span>
      </TooltipTrigger>
      <TooltipContent>{HINT[status](target)}</TooltipContent>
    </Tooltip>
  )
}

export function FirmwareStatusText({ status, target }: { status: FirmwareStatus; target: string | null }) {
  const meta = FIRMWARE_META[status]
  const Icon = meta.icon
  return (
    <span className={cn("inline-flex items-center gap-1 text-xs font-medium", meta.className)}>
      <Icon className="size-3.5" />
      {status === "outdated" ? `Update auf ${target} verfügbar` : meta.label}
    </span>
  )
}
