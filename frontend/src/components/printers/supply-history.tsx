import { CalendarRange, Table2, TrendingUp } from "lucide-react"
import { useEffect, useMemo, useRef, useState } from "react"

import { supplyColor, TONER_LABEL, tonerColor } from "@/components/printers/supply-bar"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { type HistoryPoint, usePrinterHistory } from "@/hooks/use-printers"
import { formatNumber } from "@/lib/format"
import { cn } from "@/lib/utils"

// ------------------------------------------------------------------ Zeitraum
type RangeKey = "1d" | "7d" | "30d" | "90d" | "365d" | "custom"
const RANGES: { key: RangeKey; label: string; days: number }[] = [
  { key: "1d", label: "24 Std.", days: 1 },
  { key: "7d", label: "7 Tage", days: 7 },
  { key: "30d", label: "30 Tage", days: 30 },
  { key: "90d", label: "90 Tage", days: 90 },
  { key: "365d", label: "1 Jahr", days: 365 },
]

const toDateInput = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`

function utc(value: string) {
  return new Date(/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`)
}

// ------------------------------------------------------------------ Datenaufbereitung
interface Series {
  key: string
  name: string // kurz, für Beschriftung am Linienende
  description: string // vollständig, für Legende/Tooltip
  color: string
  dashed: boolean
  values: (number | null)[]
}

function buildSeries(points: HistoryPoint[]): Series[] {
  const map = new Map<string, Series>()
  points.forEach((point, i) => {
    for (const s of point.supplies ?? []) {
      const key = s.description ?? "?"
      if (!map.has(key)) {
        const toner = tonerColor(s)
        map.set(key, {
          key,
          name: toner ? TONER_LABEL[toner] : key.length > 16 ? `${key.slice(0, 15)}…` : key,
          description: key,
          color: supplyColor(s) ?? "var(--toner-other)",
          dashed: !toner,
          values: new Array(points.length).fill(null),
        })
      }
      map.get(key)!.values[i] = s.percent
    }
  })
  // nur Reihen mit mindestens einem Prozentwert; Tonerfarben in fester Reihenfolge zuerst
  const order = ["Schwarz", "Cyan", "Magenta", "Gelb"]
  return [...map.values()]
    .filter((s) => s.values.some((v) => v !== null))
    .sort((a, b) => {
      const ia = order.indexOf(a.name)
      const ib = order.indexOf(b.name)
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.name.localeCompare(b.name)
    })
}

// ------------------------------------------------------------------ Zeitachse
function timeTicks(start: number, end: number, width: number) {
  const count = Math.max(2, Math.min(7, Math.floor(width / 110)))
  const span = end - start
  const day = 86_400_000
  const fmt: Intl.DateTimeFormatOptions =
    span <= 2 * day
      ? { hour: "2-digit", minute: "2-digit" }
      : span <= 120 * day
        ? { day: "2-digit", month: "2-digit" }
        : { month: "short", year: "2-digit" }
  const formatter = new Intl.DateTimeFormat("de-DE", fmt)
  return Array.from({ length: count }, (_, i) => {
    const t = start + (span * i) / (count - 1)
    return { t, label: formatter.format(new Date(t)) }
  })
}

const tooltipTime = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium", timeStyle: "short" })

// ------------------------------------------------------------------ Diagramm
const HEIGHT = 280
const M = { top: 12, right: 120, bottom: 28, left: 44 }

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    if (!ref.current) return
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    observer.observe(ref.current)
    return () => observer.disconnect()
  }, [])
  return [ref, width] as const
}

function LineChart({
  times,
  series,
  start,
  end,
}: {
  times: number[]
  series: Series[]
  start: number
  end: number
}) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const plotW = Math.max(0, width - M.left - M.right)
  const plotH = HEIGHT - M.top - M.bottom
  const x = (t: number) => M.left + ((t - start) / (end - start || 1)) * plotW
  const y = (v: number) => M.top + (1 - v / 100) * plotH

  // Linien mit Lücken, wo kein Wert vorliegt
  const paths = series.map((s) => {
    let d = ""
    let pen = false
    s.values.forEach((v, i) => {
      if (v === null) {
        pen = false
        return
      }
      d += `${pen ? "L" : "M"}${x(times[i]).toFixed(1)},${y(v).toFixed(1)}`
      pen = true
    })
    return d
  })

  // Beschriftung am Linienende, überlappende auseinanderschieben
  const labels = useMemo(() => {
    const items = series
      .map((s) => {
        const last = s.values.findLastIndex((v) => v !== null)
        return last < 0 ? null : { s, value: s.values[last]!, y: y(s.values[last]!), lastX: x(times[last]) }
      })
      .filter((v): v is NonNullable<typeof v> => v !== null)
      .sort((a, b) => a.y - b.y)
    const gap = 15
    for (let i = 1; i < items.length; i++) items[i].y = Math.max(items[i].y, items[i - 1].y + gap)
    const overflow = items.length ? items[items.length - 1].y - (M.top + plotH) : 0
    if (overflow > 0) {
      items.forEach((it) => (it.y -= overflow))
      for (let i = items.length - 2; i >= 0; i--) items[i].y = Math.min(items[i].y, items[i + 1].y - gap)
    }
    return items
  }, [series, times, width, start, end])

  function onMove(event: React.MouseEvent<SVGRectElement>) {
    const rect = event.currentTarget.getBoundingClientRect()
    const t = start + ((event.clientX - rect.left) / rect.width) * (end - start)
    let best = 0
    times.forEach((ti, i) => {
      if (Math.abs(ti - t) < Math.abs(times[best] - t)) best = i
    })
    setHover(times.length ? best : null)
  }

  const ticks = timeTicks(start, end, plotW)
  const hoverX = hover !== null ? x(times[hover]) : 0
  const hoverRows =
    hover !== null
      ? series
          .map((s) => ({ s, v: s.values[hover] }))
          .filter((r) => r.v !== null)
          .sort((a, b) => (b.v ?? 0) - (a.v ?? 0))
      : []

  return (
    <div ref={ref} className="relative w-full select-none" style={{ height: HEIGHT }}>
      {width > 0 && (
        <svg width={width} height={HEIGHT} role="img" aria-label="Verlauf der Füllstände in Prozent">
          {/* Raster */}
          {[0, 25, 50, 75, 100].map((v) => (
            <g key={v}>
              <line x1={M.left} x2={M.left + plotW} y1={y(v)} y2={y(v)} className="stroke-border" strokeWidth={1} />
              <text x={M.left - 8} y={y(v)} dy="0.32em" textAnchor="end" className="fill-muted-foreground text-[11px]">
                {v} %
              </text>
            </g>
          ))}
          {ticks.map((tick, i) => (
            <text
              key={tick.t}
              x={x(tick.t)}
              y={HEIGHT - 8}
              textAnchor={i === 0 ? "start" : i === ticks.length - 1 ? "end" : "middle"}
              className="fill-muted-foreground text-[11px]"
            >
              {tick.label}
            </text>
          ))}
          {/* Linien */}
          {series.map((s, i) => (
            <path
              key={s.key}
              d={paths[i]}
              fill="none"
              stroke={s.color}
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
              strokeDasharray={s.dashed ? "6 4" : undefined}
            />
          ))}
          {/* Einzelpunkte sichtbar machen, wenn es nur einen Messwert gibt */}
          {times.length === 1 &&
            series.map((s) =>
              s.values[0] !== null ? (
                <circle key={s.key} cx={x(times[0])} cy={y(s.values[0]!)} r={4} fill={s.color} className="stroke-card" strokeWidth={2} />
              ) : null,
            )}
          {/* Beschriftung am Ende */}
          {labels.map(({ s, value, y: ly, lastX }) => (
            <g key={s.key}>
              <line x1={lastX + 4} x2={M.left + plotW + 6} y1={y(value)} y2={ly} stroke={s.color} strokeWidth={1} opacity={0.5} />
              <circle cx={M.left + plotW + 10} cy={ly} r={3} fill={s.color} />
              <text x={M.left + plotW + 17} y={ly} dy="0.32em" className="fill-foreground text-[11px]">
                {s.name} <tspan className="fill-muted-foreground tabular-nums">{value} %</tspan>
              </text>
            </g>
          ))}
          {/* Fadenkreuz */}
          {hover !== null && (
            <g pointerEvents="none">
              <line x1={hoverX} x2={hoverX} y1={M.top} y2={M.top + plotH} className="stroke-muted-foreground" strokeWidth={1} strokeDasharray="3 3" />
              {hoverRows.map(({ s, v }) => (
                <circle key={s.key} cx={hoverX} cy={y(v!)} r={4} fill={s.color} className="stroke-card" strokeWidth={2} />
              ))}
            </g>
          )}
          <rect
            x={M.left}
            y={M.top}
            width={plotW}
            height={plotH}
            fill="transparent"
            onMouseMove={onMove}
            onMouseLeave={() => setHover(null)}
          />
        </svg>
      )}
      {hover !== null && hoverRows.length > 0 && (
        <div
          className="pointer-events-none absolute z-10 min-w-44 rounded-md border bg-popover px-3 py-2 text-xs shadow-md"
          style={{
            top: M.top,
            left: hoverX > width / 2 ? undefined : hoverX + 12,
            right: hoverX > width / 2 ? width - hoverX + 12 : undefined,
          }}
        >
          <div className="mb-1.5 font-medium">{tooltipTime.format(new Date(times[hover]))}</div>
          {hoverRows.map(({ s, v }) => (
            <div key={s.key} className="flex items-center justify-between gap-4 py-0.5">
              <span className="flex items-center gap-1.5 text-muted-foreground">
                <span className="inline-block h-0.5 w-3 rounded" style={{ backgroundColor: s.color }} />
                {s.description}
              </span>
              <span className="font-medium tabular-nums">{v} %</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ------------------------------------------------------------------ Karte
export function SupplyHistory({ printerId }: { printerId: number }) {
  const [range, setRange] = useState<RangeKey>("30d")
  const [custom, setCustom] = useState(() => {
    const end = new Date()
    return { from: toDateInput(new Date(end.getTime() - 30 * 86_400_000)), to: toDateInput(end) }
  })
  const [showTable, setShowTable] = useState(false)

  // Zeitraum: Voreinstellungen auf die Minute gerundet, damit die Abfrage stabil im Cache bleibt
  const { start, end } = useMemo(() => {
    if (range === "custom") {
      const from = new Date(`${custom.from}T00:00:00`)
      const to = new Date(`${custom.to}T23:59:59`)
      return { start: from, end: to }
    }
    const now = new Date(Math.ceil(Date.now() / 60_000) * 60_000)
    const days = RANGES.find((r) => r.key === range)!.days
    return { start: new Date(now.getTime() - days * 86_400_000), end: now }
  }, [range, custom])

  const validRange = start < end
  const history = usePrinterHistory(printerId, start, validRange ? end : new Date(start.getTime() + 1))
  const points = history.data?.points ?? []
  const times = points.map((p) => utc(p.taken_at).getTime())
  const series = useMemo(() => buildSeries(points), [points])
  const delta = (key: "page_count" | "page_count_mono" | "page_count_color") => {
    // nur Zuwächse zählen – ein Rücksprung (Gerätetausch, Zähler zurückgesetzt) ergibt sonst negative Werte
    const values = points.map((p) => p[key]).filter((v): v is number => v !== null)
    if (values.length < 2) return null
    let sum = 0
    for (let i = 1; i < values.length; i++) sum += Math.max(0, values[i] - values[i - 1])
    return sum
  }
  const printed = delta("page_count")
  const printedColor = delta("page_count_color")
  const printedMono = delta("page_count_mono")
  const hasSplit = points.some((p) => p.page_count_color !== null)

  return (
    <Card>
      <CardHeader className="gap-3">
        <div className="flex flex-col gap-1">
          <CardTitle className="flex items-center gap-2 text-base">
            <TrendingUp className="size-4 text-muted-foreground" /> Verlauf der Füllstände
          </CardTitle>
          <CardDescription>
            Gespeichert wird stündlich und bei jeder manuellen Abfrage.
            {history.data && history.data.total > history.data.points.length &&
              ` Für die Anzeige ausgedünnt (${formatNumber(history.data.total)} Einträge).`}
          </CardDescription>
        </div>
        {/* Filter in einer Zeile über dem Diagramm */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-md border p-0.5" role="group" aria-label="Zeitraum">
            {RANGES.map((r) => (
              <button
                key={r.key}
                type="button"
                onClick={() => setRange(r.key)}
                className={cn(
                  "rounded px-2.5 py-1 text-xs font-medium transition-colors",
                  range === r.key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent",
                )}
              >
                {r.label}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setRange("custom")}
              className={cn(
                "inline-flex items-center gap-1 rounded px-2.5 py-1 text-xs font-medium transition-colors",
                range === "custom" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent",
              )}
            >
              <CalendarRange className="size-3.5" /> Zeitraum
            </button>
          </div>
          {range === "custom" && (
            <div className="flex items-center gap-2 text-xs">
              <Input
                type="date"
                aria-label="Von"
                className="h-8 w-36"
                value={custom.from}
                max={custom.to}
                onChange={(e) => e.target.value && setCustom({ ...custom, from: e.target.value })}
              />
              <span className="text-muted-foreground">bis</span>
              <Input
                type="date"
                aria-label="Bis"
                className="h-8 w-36"
                value={custom.to}
                min={custom.from}
                onChange={(e) => e.target.value && setCustom({ ...custom, to: e.target.value })}
              />
            </div>
          )}
          <Button variant="ghost" size="sm" className="ml-auto" onClick={() => setShowTable(!showTable)}>
            {showTable ? <TrendingUp /> : <Table2 />}
            {showTable ? "Diagramm" : "Tabelle"}
          </Button>
        </div>
      </CardHeader>
      <CardContent className="grid gap-4">
        {printed !== null && (
          <div className="flex items-baseline gap-2">
            <span className="text-2xl font-semibold tabular-nums">{formatNumber(printed)}</span>
            <span className="text-sm text-muted-foreground">
              Seiten im gewählten Zeitraum gedruckt
              {printedColor !== null && printedMono !== null && (
                <>
                  {" "}
                  – davon <span className="font-medium text-foreground tabular-nums">{formatNumber(printedMono)}</span> S/W
                  und <span className="font-medium text-foreground tabular-nums">{formatNumber(printedColor)}</span> Farbe
                </>
              )}
            </span>
          </div>
        )}
        {!validRange && <p className="text-sm text-destructive">Der Beginn muss vor dem Ende liegen.</p>}
        {history.isPending ? (
          <Skeleton className="h-[280px] w-full" />
        ) : series.length === 0 ? (
          <div className="flex h-40 items-center justify-center rounded-md border border-dashed text-sm text-muted-foreground">
            Für diesen Zeitraum liegen noch keine Füllstände vor.
          </div>
        ) : showTable ? (
          <div className="max-h-[320px] overflow-auto rounded-md border">
            <Table>
              <TableHeader className="sticky top-0 bg-card">
                <TableRow>
                  <TableHead className="pl-3">Zeitpunkt</TableHead>
                  {series.map((s) => (
                    <TableHead key={s.key} className="text-right">
                      {s.name}
                    </TableHead>
                  ))}
                  <TableHead className={cn("text-right", !hasSplit && "pr-3")}>Seiten</TableHead>
                  {hasSplit && (
                    <>
                      <TableHead className="text-right">S/W</TableHead>
                      <TableHead className="pr-3 text-right">Farbe</TableHead>
                    </>
                  )}
                </TableRow>
              </TableHeader>
              <TableBody>
                {[...points.keys()].reverse().map((i) => (
                  <TableRow key={i}>
                    <TableCell className="pl-3 text-xs">{tooltipTime.format(new Date(times[i]))}</TableCell>
                    {series.map((s) => (
                      <TableCell key={s.key} className="text-right tabular-nums">
                        {s.values[i] === null ? "–" : `${s.values[i]} %`}
                      </TableCell>
                    ))}
                    <TableCell className={cn("text-right tabular-nums", !hasSplit && "pr-3")}>
                      {formatNumber(points[i].page_count)}
                    </TableCell>
                    {hasSplit && (
                      <>
                        <TableCell className="text-right tabular-nums">{formatNumber(points[i].page_count_mono)}</TableCell>
                        <TableCell className="pr-3 text-right tabular-nums">{formatNumber(points[i].page_count_color)}</TableCell>
                      </>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        ) : (
          <>
            {/* Legende (Identität nie nur über Farbe) */}
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
              {series.map((s) => (
                <span key={s.key} className="inline-flex items-center gap-1.5">
                  <svg width="18" height="6" aria-hidden>
                    <line x1="1" x2="17" y1="3" y2="3" stroke={s.color} strokeWidth="2" strokeLinecap="round" strokeDasharray={s.dashed ? "4 3" : undefined} />
                  </svg>
                  {s.description}
                </span>
              ))}
            </div>
            <LineChart times={times} series={series} start={start.getTime()} end={end.getTime()} />
          </>
        )}
      </CardContent>
    </Card>
  )
}
