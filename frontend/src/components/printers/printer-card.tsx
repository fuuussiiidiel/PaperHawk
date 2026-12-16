import { CircleAlert, Cpu, ExternalLink, FileStack, MapPin } from "lucide-react"
import { Link } from "react-router"

import { FirmwareHint } from "@/components/printers/firmware-badge"
import { StateBadge, StateDot } from "@/components/printers/state"
import { SupplyBar } from "@/components/printers/supply-bar"
import { Card } from "@/components/ui/card"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { formatNumber, formatPageSplit, formatRelative } from "@/lib/format"
import type { PrinterSummary } from "@/lib/types"
import { cn } from "@/lib/utils"

export function PrinterCard({ printer, showCustomer = false }: { printer: PrinterSummary; showCustomer?: boolean }) {
  // Verbrauchsmaterial mit Prozentangabe zuerst, Auffangbehälter ans Ende
  const supplies = [...printer.supplies].sort(
    (a, b) => Number(a.kind === "Auffangbehälter") - Number(b.kind === "Auffangbehälter"),
  )
  const place = printer.location || (printer.sys_location ? `${printer.sys_location} (laut Gerät)` : "")
  const location = showCustomer && printer.customer ? `${printer.customer.name} · ${place}` : place
  const subtitle = printer.display_name !== printer.model ? printer.model : null

  return (
    <Card
      className={cn(
        "group relative gap-0 overflow-hidden py-0 transition-shadow hover:shadow-md",
        (printer.state === "error" || printer.state === "offline") && "border-destructive/40",
        printer.state === "warning" && "border-warning/50",
        printer.state === "disabled" && "opacity-60",
      )}
    >
      <Link to={`/drucker/${printer.id}`} className="absolute inset-0 z-0" aria-label={printer.display_name} />
      <div className="flex items-start justify-between gap-3 p-4 pb-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <StateDot state={printer.state} />
            <h3 className="truncate font-semibold">{printer.display_name}</h3>
          </div>
          <p className="mt-0.5 truncate text-xs text-muted-foreground">
            {subtitle ? `${subtitle} · ` : ""}
            {printer.host}
          </p>
        </div>
        <StateBadge state={printer.state} />
      </div>

      {printer.state === "no_access" && (
        <div className="mx-4 mb-3 rounded-md bg-destructive/10 px-2.5 py-1.5 text-xs text-destructive">
          SNMP-Zugriff verweigert – Zugangsdaten prüfen (Details auf der Detailseite).
        </div>
      )}
      {printer.state === "sleeping" && (
        <div className="mx-4 mb-3 rounded-md bg-sky-500/10 px-2.5 py-1.5 text-xs text-sky-800 dark:text-sky-300">
          {printer.reachable
            ? "Im Energiesparmodus – die Werte sind trotzdem aktuell."
            : "Schläft und ist nach dem Wecken nicht rechtzeitig aufgewacht – angezeigt werden die Werte der letzten Abfrage."}
        </div>
      )}
      {printer.state_reasons.length > 0 && !["offline", "sleeping", "no_access", "disabled"].includes(printer.state) && (
        <div
          className={cn(
            "mx-4 mb-3 flex items-start gap-1.5 rounded-md px-2.5 py-1.5 text-xs",
            printer.state === "error"
              ? "bg-destructive/10 text-destructive"
              : "bg-warning/12 text-amber-800 dark:text-warning",
          )}
        >
          <CircleAlert className="mt-px size-3.5 shrink-0" />
          <span>{printer.state_reasons.join(" · ")}</span>
        </div>
      )}
      {printer.state === "offline" && (
        <div className="mx-4 mb-3 rounded-md bg-destructive/10 px-2.5 py-1.5 text-xs text-destructive">
          {printer.last_success_at
            ? `Keine Antwort – zuletzt erreicht ${formatRelative(printer.last_success_at)}`
            : "Noch nie erreicht – Adresse, SNMP-Community und Firewall (UDP 161) prüfen."}
        </div>
      )}

      <div className="grid gap-2.5 px-4 pb-4">
        {supplies.length > 0 ? (
          supplies.slice(0, 6).map((s) => <SupplyBar key={s.index} supply={s} compact />)
        ) : (
          <p className="text-xs text-muted-foreground">Keine Angaben zum Verbrauchsmaterial.</p>
        )}
        {supplies.length > 6 && (
          <p className="text-xs text-muted-foreground">+ {supplies.length - 6} weitere</p>
        )}
      </div>

      <div className="mt-auto grid grid-cols-2 gap-x-3 gap-y-1.5 border-t bg-muted/30 px-4 py-3 text-xs text-muted-foreground">
        <span
          className="flex min-w-0 items-center gap-1.5"
          title={
            printer.page_count_color !== null
              ? `Seitenzähler: ${formatPageSplit(printer.page_count_mono, printer.page_count_color)}`
              : "Seitenzähler"
          }
        >
          <FileStack className="size-3.5 shrink-0" />
          <span className="truncate tabular-nums">{formatNumber(printer.page_count)} Seiten</span>
        </span>
        <span className="flex min-w-0 items-center gap-1.5" title="Firmware">
          <Cpu className="size-3.5 shrink-0" />
          <span className={cn("truncate", !printer.firmware && "italic")}>{printer.firmware ?? "unbekannt"}</span>
          <FirmwareHint status={printer.firmware_status} target={printer.firmware_target} />
        </span>
        <span
          className="flex min-w-0 items-center gap-1.5"
          title={[location, printer.user_name].filter(Boolean).join(" – ") || "Standort fehlt"}
        >
          <MapPin className="size-3.5 shrink-0" />
          <span className={cn("truncate", !printer.site && "text-amber-700 dark:text-warning")}>
            {printer.site ? location : "Standort fehlt"}
          </span>
        </span>
        <span className="flex items-center justify-end gap-2">
          <span title="Letzte Abfrage">{formatRelative(printer.last_poll_at)}</span>
          {printer.web_ui_url && (
            <Tooltip>
              <TooltipTrigger asChild>
                <a
                  href={printer.web_ui_url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="relative z-10 rounded p-0.5 hover:bg-accent hover:text-foreground"
                  onClick={(e) => e.stopPropagation()}
                >
                  <ExternalLink className="size-3.5" />
                </a>
              </TooltipTrigger>
              <TooltipContent>Weboberfläche des Druckers öffnen</TooltipContent>
            </Tooltip>
          )}
        </span>
      </div>
    </Card>
  )
}
