import { ArrowLeft, CircleAlert, ExternalLink, Info, Loader2, Pencil, RefreshCw, Trash2 } from "lucide-react"
import { type ReactNode, useState } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router"
import { toast } from "sonner"

import { FirmwareStatusText } from "@/components/printers/firmware-badge"
import { PrinterDialog } from "@/components/printers/printer-dialog"
import { SupplyHistory } from "@/components/printers/supply-history"
import { StateBadge } from "@/components/printers/state"
import { SupplyBar } from "@/components/printers/supply-bar"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { PrinterNotificationsCard } from "@/components/notifications/printer-card"
import { PrinterSecurityCard } from "@/components/security/printer-security-card"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableRow } from "@/components/ui/table"
import { useMe } from "@/hooks/use-auth"
import { isAdmin, isSuperadmin } from "@/lib/roles"
import { SnmpRawValues } from "@/components/printers/snmp-raw-values"
import { cn } from "@/lib/utils"
import { useDeletePrinter, usePollPrinter, usePrinter } from "@/hooks/use-printers"
import { formatDateTime, formatNumber, formatRelative, formatValue } from "@/lib/format"

function InfoList({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="divide-y text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="flex items-start justify-between gap-4 py-2">
          <dt className="shrink-0 text-muted-foreground">{label}</dt>
          <dd className="min-w-0 text-right font-medium break-words">{value ?? "–"}</dd>
        </div>
      ))}
    </dl>
  )
}

export function PrinterDetailPage() {
  const id = Number(useParams().id)
  const { data: me } = useMe()
  const printer = usePrinter(id)
  const poll = usePollPrinter()
  const remove = useDeletePrinter()
  const navigate = useNavigate()
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const admin = isAdmin(me)
  const superadmin = isSuperadmin(me)
  const [params, setParams] = useSearchParams()
  const tab = params.get("tab") === "snmp" ? "snmp" : "overview"
  const setTab = (next: "overview" | "snmp") =>
    setParams(next === "snmp" ? { tab: "snmp" } : {}, { replace: true })

  if (printer.isPending) {
    return (
      <div className="grid gap-4">
        <Skeleton className="h-16 w-1/2" />
        <Skeleton className="h-64" />
      </div>
    )
  }
  if (printer.isError || !printer.data) {
    return (
      <div className="py-20 text-center">
        <p className="text-muted-foreground">Drucker nicht gefunden.</p>
        <Button variant="outline" className="mt-4" asChild>
          <Link to="/drucker">Zur Druckerliste</Link>
        </Button>
      </div>
    )
  }
  const p = printer.data
  const consumables = p.supplies.filter((s) => s.kind !== "Auffangbehälter")
  const receptacles = p.supplies.filter((s) => s.kind === "Auffangbehälter")

  return (
    <>
      <Link
        to="/drucker"
        className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="size-4" /> Alle Drucker
      </Link>

      <div className="mb-6 flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-2xl font-semibold tracking-tight">{p.display_name}</h2>
            <StateBadge state={p.state} />
          </div>
          <p className="text-sm text-muted-foreground">
            {[p.model, p.host, p.location || p.sys_location, p.user_name].filter(Boolean).join(" · ")}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            disabled={poll.isPending}
            onClick={() =>
              poll.mutate(p.id, {
                onSuccess: (r) =>
                  r.collector
                    ? toast.info(`Abfrage beim Sammler „${r.collector.name}“ angefordert – Ergebnis in wenigen Sekunden.`)
                    : r.reachable
                      ? toast.success("Werte aktualisiert.")
                      : toast.warning("Drucker antwortet nicht."),
                onError: (e) => toast.error(e.message),
              })
            }
          >
            {poll.isPending ? <Loader2 className="animate-spin" /> : <RefreshCw />}
            Jetzt abfragen
          </Button>
          {p.web_ui_url && (
            <Button variant="outline" asChild>
              <a href={p.web_ui_url} target="_blank" rel="noreferrer noopener">
                <ExternalLink /> Weboberfläche
              </a>
            </Button>
          )}
          {admin && (
            <>
              <Button variant="outline" onClick={() => setEditing(true)}>
                <Pencil /> Bearbeiten
              </Button>
              <Button
                variant="outline"
                className="text-destructive hover:text-destructive"
                onClick={() => setDeleting(true)}
              >
                <Trash2 /> Entfernen
              </Button>
            </>
          )}
        </div>
      </div>

      {superadmin && (
        <div className="mb-6 flex gap-1 border-b" role="tablist">
          {(
            [
              ["overview", "Übersicht"],
              ["snmp", "SNMP-Rohwerte"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
              className={cn(
                "-mb-px border-b-2 px-3 py-2 text-sm font-medium transition-colors",
                tab === key
                  ? "border-primary text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      {tab === "snmp" && superadmin && <SnmpRawValues printer={p} />}

      <div hidden={tab === "snmp" && superadmin}>
      {p.state === "offline" && (
        <div className="mb-6 flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          <CircleAlert className="mt-0.5 size-4 shrink-0" />
          <div>
            <div className="font-medium">Der Drucker antwortet nicht.</div>
            <div className="text-destructive/80">
              {p.last_success_at
                ? `Zuletzt erreicht: ${formatDateTime(p.last_success_at)}. Die angezeigten Werte stammen von dieser Abfrage.`
                : "Er wurde noch nie erreicht. Bitte Adresse, Zugangsdaten (Verwaltung → Zugangsdaten), SNMP am Gerät und Firewall (UDP-Port 161) prüfen."}
              {p.poll_messages
                .filter((m) => m.includes("im Netz"))
                .map((m) => (
                  <div key={m} className="mt-1">
                    {m}
                  </div>
                ))}
            </div>
          </div>
        </div>
      )}
      {p.state === "sleeping" && p.reachable === false && (
        <div className="mb-6 flex items-start gap-2 rounded-lg border border-sky-500/30 bg-sky-500/10 px-4 py-3 text-sm text-sky-800 dark:text-sky-300">
          <CircleAlert className="mt-0.5 size-4 shrink-0" />
          <div>
            <div className="font-medium">Gerät antwortet im Netz, aber nicht per SNMP.</div>
            <div className="opacity-80">
              Meist schläft es nur – dann kommen die Werte bei einer der nächsten Abfragen. Bleibt es dabei: SNMP am Gerät
              aktiviert? Zugang {p.snmp_access.summary} ({p.snmp_access.label}) – bei SNMPv3 Benutzer, Kennwörter, Verfahren
              und Kontext genau wie am Gerät?
            </div>
          </div>
        </div>
      )}
      {p.state === "no_access" && (
        <div className="mb-6 flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          <CircleAlert className="mt-0.5 size-4 shrink-0" />
          <div>
            <div className="font-medium">Der Drucker verweigert den SNMP-Zugriff.</div>
            {p.poll_messages.map((m) => (
              <div key={m} className="text-destructive/80">
                {m.replace(/^[^:]+: /, "")}
              </div>
            ))}
            <div className="text-destructive/80">
              Zugang: {p.snmp_access.summary} ({p.snmp_access.label}). Angezeigte Werte stammen von der letzten
              erfolgreichen Abfrage{p.last_success_at ? ` (${formatDateTime(p.last_success_at)})` : ""}.
            </div>
          </div>
        </div>
      )}
      {p.state_reasons.length > 0 && !["offline", "sleeping", "no_access", "disabled"].includes(p.state) && (
        <div
          className={
            p.state === "error"
              ? "mb-6 flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive"
              : "mb-6 flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/12 px-4 py-3 text-sm text-amber-800 dark:text-warning"
          }
        >
          <CircleAlert className="mt-0.5 size-4 shrink-0" />
          <div>
            <span className="font-medium">{p.state === "error" ? "Fehler: " : "Warnung: "}</span>
            {p.state_reasons.join(" · ")}
          </div>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        {/* links: Verbrauchsmaterial und Sicherheit untereinander, rechts die Gerätedaten –
            so streckt sich keine Karte auf die Höhe der anderen */}
        <div className="grid min-w-0 content-start gap-6 lg:col-span-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Verbrauchsmaterial</CardTitle>
            <CardDescription>Füllstände laut Drucker.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4">
            {consumables.length === 0 && receptacles.length === 0 && (
              <p className="text-sm text-muted-foreground">Der Drucker liefert keine Angaben.</p>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              {consumables.map((s) => (
                <SupplyBar key={s.index} supply={s} />
              ))}
            </div>
            {receptacles.length > 0 && (
              <>
                <div className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Auffangbehälter</div>
                <div className="grid gap-4 sm:grid-cols-2">
                  {receptacles.map((s) => (
                    <SupplyBar key={s.index} supply={s} />
                  ))}
                </div>
              </>
            )}
          </CardContent>
        </Card>
        <PrinterSecurityCard printerId={p.id} />
        {admin && <PrinterNotificationsCard printerId={p.id} />}
        </div>

        <Card className="self-start">
          <CardHeader>
            <CardTitle className="text-base">Gerät</CardTitle>
          </CardHeader>
          <CardContent>
            <InfoList
              rows={[
                ["Modell", p.model],
                ["Seriennummer", p.serial && <span className="font-mono">{p.serial}</span>],
                [
                  "Firmware",
                  <span className="inline-flex flex-col items-end gap-0.5">
                    {p.firmware ?? <span className="font-normal text-muted-foreground italic">unbekannt</span>}
                    {p.firmware && <FirmwareStatusText status={p.firmware_status} target={p.firmware_target} />}
                  </span>,
                ],
                ["Seiten gesamt", formatNumber(p.page_count)],
                ...(p.page_count_color !== null
                  ? ([
                      ["davon Schwarzweiß", formatNumber(p.page_count_mono)],
                      ["davon Farbe", formatNumber(p.page_count_color)],
                    ] as [string, ReactNode][])
                  : []),
                ["IP / Host", <span className="font-mono">{p.host}</span>],
                ...(p.customer ? ([["Kunde", p.customer.name]] as [string, ReactNode][]) : []),
                [
                  "Standort",
                  p.site ? (
                    p.site.label
                  ) : (
                    <span className="font-normal text-amber-700 dark:text-warning">fehlt – bitte zuweisen</span>
                  ),
                ],
                ["Etage / Raum", [p.floor, p.room].filter(Boolean).join(" · ") || "–"],
                ["Nutzer", p.user_name || "–"],
                ["MAC", p.mac && <span className="font-mono">{p.mac}</span>],
                ["Hostname", p.sys_name],
                ["Standort laut Gerät", p.sys_location],
              ]}
            />
          </CardContent>
        </Card>

        <div className="lg:col-span-3">
          <SupplyHistory printerId={p.id} />
        </div>

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">Alle Werte</CardTitle>
            <CardDescription>
              Ausgelesen mit Profil{" "}
              {p.profile_chain.map((id) => (
                <Badge key={id} variant="outline" className="mr-1 font-mono">
                  {id}
                </Badge>
              ))}
            </CardDescription>
          </CardHeader>
          <CardContent className="px-0">
            <Table>
              <TableBody>
                {p.metrics.map((m) => (
                  <TableRow key={m.key}>
                    <TableCell className="w-1/3 pl-6 text-muted-foreground">{m.label}</TableCell>
                    <TableCell className="pr-6 whitespace-normal break-words">
                      {m.error ? (
                        <span className="text-destructive">Fehler: {m.error}</span>
                      ) : (
                        <span className={m.value === null || m.value === undefined ? "text-muted-foreground" : ""}>
                          {formatValue(m.value, m.unit)}
                        </span>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Überwachung</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4">
            <InfoList
              rows={[
                [
                  "Abfrage über",
                  p.collector ? (
                    <span className={p.collector.online ? "" : "text-destructive"}>
                      Sammler „{p.collector.name}“{p.collector.online ? "" : " – offline"}
                    </span>
                  ) : (
                    "PaperHawk-Server"
                  ),
                ],
                [
                  "Letzte Abfrage",
                  p.last_poll_at ? (
                    <span className="inline-flex flex-col items-end">
                      {formatDateTime(p.last_poll_at)}
                      <span className="text-xs font-normal text-muted-foreground">
                        {formatRelative(p.last_poll_at)}
                        {p.reachable === false ? " · ohne Antwort" : ""}
                      </span>
                    </span>
                  ) : (
                    "–"
                  ),
                ],
                ["Zuletzt erreicht", formatDateTime(p.last_success_at)],
                ["Abfragedauer", p.duration_ms !== null ? `${formatNumber(p.duration_ms)} ms` : "–"],
                ["Profil", p.profile_name],
                ["Profil erzwungen", p.profile_override ?? "nein (automatisch)"],
                [
                  "SNMP-Zugang",
                  <span className="inline-flex flex-col items-end">
                    {p.snmp_access.summary}
                    <span className="text-xs font-normal text-muted-foreground">{p.snmp_access.label}</span>
                  </span>,
                ],
                ["SNMP-Port", p.snmp_port ? `${p.snmp_port} (am Drucker)` : `${p.snmp_port_effective} (Standard)`],
                [
                  "Warnschwelle",
                  `${p.low_supply_effective} % (${{ printer: "am Drucker", customer: "Kunde", global: "Vorgabe für alle" }[p.low_supply_source]})`,
                ],
                [
                  "Web-Anmeldung",
                  <span className="inline-flex flex-col items-end">
                    {p.web_access.summary}
                    <span className="text-xs font-normal text-muted-foreground">{p.web_access.label}</span>
                  </span>,
                ],
                ["Überwachung", p.enabled ? "aktiv" : "pausiert"],
                ["Hinzugefügt", formatDateTime(p.created_at)],
              ]}
            />
            {p.notes && (
              <div className="rounded-md bg-muted px-3 py-2 text-sm whitespace-pre-wrap">{p.notes}</div>
            )}
            {p.poll_messages.length > 0 && (
              <div className="grid gap-1 rounded-md border px-3 py-2 text-xs text-muted-foreground">
                <div className="flex items-center gap-1 font-medium text-foreground">
                  <Info className="size-3.5" /> Hinweise der letzten Abfrage
                  {p.last_poll_at && <span className="font-normal text-muted-foreground">· {formatDateTime(p.last_poll_at)}</span>}
                </div>
                {p.poll_messages.map((m) => (
                  <div key={m}>{m}</div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
      </div>

      <PrinterDialog open={editing} onOpenChange={setEditing} printer={p} />
      <AlertDialog open={deleting} onOpenChange={setDeleting}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Drucker entfernen?</AlertDialogTitle>
            <AlertDialogDescription>
              {p.display_name} ({p.host}) wird nicht mehr überwacht. Der gespeicherte Verlauf wird ebenfalls gelöscht.
              Zum vorübergehenden Aussetzen besser unter „Bearbeiten“ die Überwachung pausieren.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Abbrechen</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              onClick={() =>
                remove.mutate(p.id, {
                  onSuccess: () => {
                    toast.success(`${p.display_name} entfernt.`)
                    navigate("/drucker")
                  },
                  onError: (e) => toast.error(e.message),
                })
              }
            >
              Entfernen
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
