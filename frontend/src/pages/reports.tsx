import { useQuery } from "@tanstack/react-query"
import { CalendarRange, Download, Info } from "lucide-react"
import { useMemo, useState } from "react"
import { Link } from "react-router"

import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { useShowCustomer } from "@/components/customer-select"
import { customerParam, useSelectedCustomer } from "@/lib/customer"
import { formatNumber } from "@/lib/format"
import type { GroupUsage, PagesReport } from "@/lib/types"
import { cn } from "@/lib/utils"

type Preset = "month" | "last_month" | "30d" | "quarter" | "year" | "last_year" | "custom"
type Group = PagesReport["group"]

const PRESETS: { key: Preset; label: string }[] = [
  { key: "month", label: "Dieser Monat" },
  { key: "last_month", label: "Letzter Monat" },
  { key: "30d", label: "30 Tage" },
  { key: "quarter", label: "Quartal" },
  { key: "year", label: "Dieses Jahr" },
  { key: "last_year", label: "Letztes Jahr" },
]

const GROUPS: { key: Group; label: string }[] = [
  { key: "printer", label: "Drucker" },
  { key: "customer", label: "Kunde" },
  { key: "site", label: "Standort" },
  { key: "user", label: "Nutzer" },
  { key: "model", label: "Modell" },
  { key: "vendor", label: "Hersteller" },
]

const toInput = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`

function range(preset: Preset, custom: { from: string; to: string }): { start: Date; end: Date } {
  const now = new Date()
  const y = now.getFullYear()
  const m = now.getMonth()
  switch (preset) {
    case "month":
      return { start: new Date(y, m, 1), end: now }
    case "last_month":
      return { start: new Date(y, m - 1, 1), end: new Date(y, m, 1) }
    case "quarter":
      return { start: new Date(y, Math.floor(m / 3) * 3, 1), end: now }
    case "year":
      return { start: new Date(y, 0, 1), end: now }
    case "last_year":
      return { start: new Date(y - 1, 0, 1), end: new Date(y, 0, 1) }
    case "custom":
      return { start: new Date(`${custom.from}T00:00:00`), end: new Date(`${custom.to}T23:59:59`) }
    default:
      return { start: new Date(now.getTime() - 30 * 86_400_000), end: now }
  }
}

const dateFmt = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium" })

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <Card className="gap-1 px-4 py-3">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="text-2xl font-semibold tabular-nums">{value}</div>
      {sub && <div className="text-xs text-muted-foreground">{sub}</div>}
    </Card>
  )
}

/** Gestapelte Balken S/W + Farbe (+ unbekannte Aufteilung schraffiert), direkt beschriftet. */
function PagesChart({ groups }: { groups: GroupUsage[] }) {
  const [hover, setHover] = useState<string | null>(null)
  const top = groups.slice(0, 15)
  const max = Math.max(1, ...top.map((g) => g.total))
  return (
    <div className="grid gap-2">
      <div className="flex flex-wrap gap-4 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block size-2.5 rounded-sm" style={{ background: "var(--pages-mono)" }} /> Schwarzweiß
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block size-2.5 rounded-sm" style={{ background: "var(--pages-color)" }} /> Farbe
        </span>
        {top.some((g) => g.unknown > 0) && (
          <span className="inline-flex items-center gap-1.5">
            <span
              className="inline-block size-2.5 rounded-sm"
              style={{ backgroundImage: "repeating-linear-gradient(45deg, var(--pages-mono) 0 2px, transparent 2px 4px)" }}
            />
            Aufteilung unbekannt
          </span>
        )}
      </div>
      <div className="grid gap-1.5">
        {top.map((g) => {
          const pct = (v: number) => `${(v / max) * 100}%`
          return (
            <div
              key={g.key}
              className="relative grid grid-cols-[minmax(0,11rem)_minmax(0,1fr)_5.5rem] items-center gap-3 rounded px-1 py-0.5 hover:bg-muted/60"
              onMouseEnter={() => setHover(g.key)}
              onMouseLeave={() => setHover(null)}
            >
              <span className="truncate text-sm" title={g.label}>
                {g.label}
              </span>
              <div className="flex h-5 items-stretch">
                {g.mono > 0 && <div className="rounded-l-sm" style={{ width: pct(g.mono), background: "var(--pages-mono)" }} />}
                {g.color > 0 && (
                  <div
                    className={cn("border-l-2 border-card", g.mono === 0 && "rounded-l-sm border-l-0")}
                    style={{ width: pct(g.color), background: "var(--pages-color)" }}
                  />
                )}
                {g.unknown > 0 && (
                  <div
                    className="border-l-2 border-card"
                    style={{
                      width: pct(g.unknown),
                      backgroundImage: "repeating-linear-gradient(45deg, var(--pages-mono) 0 3px, transparent 3px 6px)",
                    }}
                  />
                )}
                <div className="flex-1" />
              </div>
              <span className="text-right text-sm font-medium tabular-nums">{formatNumber(g.total)}</span>
              {hover === g.key && (
                <div className="pointer-events-none absolute top-full left-48 z-10 mt-1 min-w-52 rounded-md border bg-popover px-3 py-2 text-xs shadow-md">
                  <div className="mb-1 font-medium">{g.label}</div>
                  {[
                    ["Schwarzweiß", g.mono],
                    ["Farbe", g.color],
                    ...(g.unknown ? [["Aufteilung unbekannt", g.unknown] as const] : []),
                  ].map(([label, value]) => (
                    <div key={label} className="flex justify-between gap-4">
                      <span className="text-muted-foreground">{label}</span>
                      <span className="tabular-nums">{formatNumber(value as number)}</span>
                    </div>
                  ))}
                  <div className="mt-1 flex justify-between gap-4 border-t pt-1">
                    <span className="text-muted-foreground">pro Tag</span>
                    <span className="tabular-nums">{g.per_day.toLocaleString("de-DE")}</span>
                  </div>
                </div>
              )}
            </div>
          )
        })}
      </div>
      {groups.length > 15 && <p className="text-xs text-muted-foreground">Diagramm: die 15 größten – alle in der Tabelle.</p>}
    </div>
  )
}

export function ReportsPage() {
  const [preset, setPreset] = useState<Preset>("month")
  const [group, setGroup] = useState<Group>("printer")
  const showCustomer = useShowCustomer(useSelectedCustomer())
  const [custom, setCustom] = useState(() => ({ from: toInput(new Date(Date.now() - 30 * 86_400_000)), to: toInput(new Date()) }))
  const { start, end } = useMemo(() => range(preset, custom), [preset, custom])
  const params = `start=${encodeURIComponent(start.toISOString())}&end=${encodeURIComponent(end.toISOString())}&group=${group}`
  const report = useQuery({
    queryKey: ["reports", params],
    queryFn: () => api.get<PagesReport>(`/reports/pages?${params}`),
    placeholderData: (prev) => prev,
    enabled: start < end,
  })
  const data = report.data
  const t = data?.total
  const coverage = data ? Math.max(0, ...data.printers.map((p) => p.covered_days)) : 0

  return (
    <>
      <PageHeader
        title="Berichte"
        description="Wie viel wurde gedruckt – je Drucker, Standort, Nutzer oder Modell, getrennt nach Schwarzweiß und Farbe."
        actions={
          <Button variant="outline" asChild>
            <a href={`/api/reports/pages.csv?${[params, customerParam()].filter(Boolean).join("&")}`} download>
              <Download /> CSV (Excel)
            </a>
          </Button>
        }
      />

      <div className="mb-5 flex flex-wrap items-center gap-2">
        <div className="inline-flex flex-wrap rounded-md border p-0.5" role="group" aria-label="Zeitraum">
          {PRESETS.map((p) => (
            <button
              key={p.key}
              type="button"
              onClick={() => setPreset(p.key)}
              className={cn(
                "rounded px-2.5 py-1 text-xs font-medium transition-colors",
                preset === p.key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent",
              )}
            >
              {p.label}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setPreset("custom")}
            className={cn(
              "inline-flex items-center gap-1 rounded px-2.5 py-1 text-xs font-medium transition-colors",
              preset === "custom" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent",
            )}
          >
            <CalendarRange className="size-3.5" /> Zeitraum
          </button>
        </div>
        {preset === "custom" && (
          <div className="flex items-center gap-2 text-xs">
            <Input type="date" aria-label="Von" className="h-8 w-36" value={custom.from} max={custom.to} onChange={(e) => e.target.value && setCustom({ ...custom, from: e.target.value })} />
            <span className="text-muted-foreground">bis</span>
            <Input type="date" aria-label="Bis" className="h-8 w-36" value={custom.to} min={custom.from} onChange={(e) => e.target.value && setCustom({ ...custom, to: e.target.value })} />
          </div>
        )}
        <div className="ml-auto flex items-center gap-2 text-sm">
          <span className="text-muted-foreground">gruppiert nach</span>
          <Select value={group} onValueChange={(v) => setGroup(v as Group)}>
            <SelectTrigger className="w-40">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {GROUPS.filter((g) => g.key !== "customer" || showCustomer).map((g) => (
                <SelectItem key={g.key} value={g.key}>
                  {g.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {!data ? (
        <Skeleton className="h-96" />
      ) : (
        <>
          <div className="mb-2 text-sm text-muted-foreground">
            {dateFmt.format(new Date(data.start))} – {dateFmt.format(new Date(data.end))} ({Math.round(data.days)} Tage)
          </div>
          {data.printers.length > 0 && coverage + 1 < data.days && (
            <div className="mb-4 flex items-start gap-2 rounded-md border bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
              <Info className="mt-px size-3.5 shrink-0" />
              Für diesen Zeitraum liegen erst Daten über etwa {Math.max(1, Math.round(coverage))} Tag(e) vor – PaperHawk
              zeichnet seit dem Hinzufügen der Drucker auf. „Pro Tag“ bezieht sich auf den ganzen Zeitraum.
            </div>
          )}
          <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Tile
              label="Gedruckte Seiten"
              value={formatNumber(t!.total)}
              sub={`${t!.printers} Drucker${t!.unknown ? ` · ${formatNumber(t!.unknown)} ohne Aufteilung` : ""}`}
            />
            <Tile label="Schwarzweiß" value={formatNumber(t!.mono)} />
            <Tile
              label="Farbe"
              value={formatNumber(t!.color)}
              sub={t!.color_share !== null ? `${t!.color_share.toLocaleString("de-DE")} % Farbanteil` : undefined}
            />
            <Tile label="Ø pro Tag" value={t!.per_day.toLocaleString("de-DE")} sub="Seiten" />
          </div>

          <div className="grid gap-6">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Gedruckte Seiten je {GROUPS.find((g) => g.key === group)?.label}</CardTitle>
                <CardDescription>Sortiert nach Menge. Niedrige Werte zeigen wenig genutzte Geräte.</CardDescription>
              </CardHeader>
              <CardContent>
                {data.groups.length ? (
                  <PagesChart groups={data.groups} />
                ) : (
                  <p className="py-10 text-center text-sm text-muted-foreground">Für diesen Zeitraum liegen keine Zählerstände vor.</p>
                )}
              </CardContent>
            </Card>

            <Card className="py-0">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="pl-4">{GROUPS.find((g) => g.key === group)?.label}</TableHead>
                    {group !== "printer" && <TableHead className="text-right">Drucker</TableHead>}
                    <TableHead className="text-right">Gedruckt</TableHead>
                    <TableHead className="text-right">S/W</TableHead>
                    <TableHead className="text-right">Farbe</TableHead>
                    <TableHead className="text-right">Farbanteil</TableHead>
                    <TableHead className={cn("text-right", group !== "printer" && "pr-4")}>Ø / Tag</TableHead>
                    {group === "printer" && (
                      <TableHead className="pr-4 text-right" title="Zählerstand des Geräts am Ende des Zeitraums">
                        Zählerstand
                      </TableHead>
                    )}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.groups.map((g) => {
                    const printer = group === "printer" ? data.printers.find((p) => String(p.printer_id) === g.key) : null
                    return (
                      <TableRow key={g.key}>
                        <TableCell className="pl-4">
                          {printer ? (
                            <>
                              <Link to={`/drucker/${printer.printer_id}`} className="font-medium hover:underline">
                                {g.label}
                              </Link>
                              <div className="text-xs text-muted-foreground">
                                {[printer.location || printer.host, printer.user_name].filter(Boolean).join(" · ")}
                              </div>
                            </>
                          ) : (
                            <span className="font-medium">{g.label}</span>
                          )}
                        </TableCell>
                        {group !== "printer" && <TableCell className="text-right tabular-nums">{g.printers}</TableCell>}
                        <TableCell className="text-right tabular-nums">
                          <div className="font-medium">{formatNumber(g.total)}</div>
                          {g.unknown > 0 && (
                            <div
                              className="text-xs whitespace-nowrap text-muted-foreground"
                              title="Ohne getrennte Zähler, z. B. vor Beginn der Aufzeichnung nach Farbe oder Farbdrucker ohne getrennte Zähler"
                            >
                              davon {formatNumber(g.unknown)} ohne Aufteilung
                            </div>
                          )}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">{g.unknown === g.total && g.total > 0 ? "–" : formatNumber(g.mono)}</TableCell>
                        <TableCell className="text-right tabular-nums">{g.unknown === g.total && g.total > 0 ? "–" : formatNumber(g.color)}</TableCell>
                        <TableCell className="text-right tabular-nums">
                          {g.color_share !== null ? `${g.color_share.toLocaleString("de-DE")} %` : "–"}
                        </TableCell>
                        <TableCell className={cn("text-right tabular-nums", group !== "printer" && "pr-4")}>
                          {g.per_day.toLocaleString("de-DE")}
                        </TableCell>
                        {group === "printer" && (
                          <TableCell className="pr-4 text-right text-muted-foreground tabular-nums">
                            {formatNumber(printer?.counter ?? null)}
                          </TableCell>
                        )}
                      </TableRow>
                    )
                  })}
                </TableBody>
              </Table>
            </Card>
          </div>
        </>
      )}
    </>
  )
}
