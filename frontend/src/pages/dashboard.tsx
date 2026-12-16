import { ArrowUpCircle, CircleCheck, Plus, Printer, RefreshCw, Search, TriangleAlert, WifiOff } from "lucide-react"
import { type ReactNode, useMemo, useState } from "react"
import { toast } from "sonner"

import { PageHeader } from "@/components/page-header"
import { PrinterCard } from "@/components/printers/printer-card"
import { PrinterDialog } from "@/components/printers/printer-dialog"
import { matchesSite, SitePicker, useSiteSelection } from "@/components/printers/site-picker"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { useMe } from "@/hooks/use-auth"
import { isAdmin, isSuperadmin } from "@/lib/roles"
import { useQuery } from "@tanstack/react-query"
import { Link } from "react-router"
import { usePrinters } from "@/hooks/use-printers"
import { api } from "@/lib/api"
import { useShowCustomer } from "@/components/customer-select"
import { useSelectedCustomer } from "@/lib/customer"
import type { PrinterState, PrinterSummary, SystemInfo } from "@/lib/types"
import { cn } from "@/lib/utils"

type Filter = "all" | "ok" | "attention" | "offline"

const FILTERS: Record<Filter, (p: PrinterSummary) => boolean> = {
  all: () => true,
  ok: (p) => p.state === "ok" || p.state === "sleeping",
  attention: (p) => p.state === "warning" || p.state === "error" || p.state === "no_access",
  offline: (p) => p.state === "offline",
}

// Sortierung: Probleme zuerst
const ORDER: Record<PrinterState, number> = {
  offline: 0,
  no_access: 1,
  error: 2,
  warning: 3,
  unknown: 4,
  ok: 5,
  sleeping: 5,
  disabled: 6,
}

function FilterCard({
  active,
  onClick,
  label,
  value,
  icon,
  tone,
}: {
  active: boolean
  onClick: () => void
  label: string
  value: number
  icon: ReactNode
  tone: string
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex items-center gap-3 rounded-xl border bg-card p-4 text-left shadow-xs transition-all hover:border-primary/40",
        active && "border-primary ring-2 ring-primary/20",
      )}
    >
      <div className={cn("flex size-10 items-center justify-center rounded-lg [&_svg]:size-5", tone)}>{icon}</div>
      <div>
        <div className="text-2xl font-semibold tabular-nums">{value}</div>
        <div className="text-xs text-muted-foreground">{label}</div>
      </div>
    </button>
  )
}

export function DashboardPage() {
  const { data: me } = useMe()
  const printers = usePrinters()
  const [filter, setFilter] = useState<Filter>("all")
  const [search, setSearch] = useState("")
  const [onlyOutdated, setOnlyOutdated] = useState(false)
  const [site, setSite] = useSiteSelection()
  const [adding, setAdding] = useState(false)
  const showCustomer = useShowCustomer(useSelectedCustomer())
  const admin = isAdmin(me)
  const system = useQuery({
    queryKey: ["system"],
    queryFn: () => api.get<SystemInfo>("/system"),
    enabled: isSuperadmin(me),
  })
  const caDays = system.data?.ca_days_left
  const everything = printers.data ?? []
  // Standortauswahl gilt für Kacheln und Liste
  const all = useMemo(() => everything.filter((p) => matchesSite(p, site)), [everything, site])

  const counts = useMemo(
    () => ({
      all: all.length,
      ok: all.filter(FILTERS.ok).length,
      attention: all.filter(FILTERS.attention).length,
      offline: all.filter(FILTERS.offline).length,
      outdated: all.filter((p) => p.firmware_status === "outdated").length,
    }),
    [all],
  )

  const visible = useMemo(() => {
    const term = search.trim().toLowerCase()
    return all
      .filter(FILTERS[filter])
      .filter((p) => !onlyOutdated || p.firmware_status === "outdated")
      .filter((p) =>
        !term
          ? true
          : [p.display_name, p.host, p.model, p.location, p.user_name, p.sys_location, p.serial, p.firmware]
              .filter(Boolean)
              .some((v) => v!.toLowerCase().includes(term)),
      )
      .sort((a, b) => ORDER[a.state] - ORDER[b.state] || a.display_name.localeCompare(b.display_name))
  }, [all, filter, search, onlyOutdated])

  async function refreshAll() {
    await api.post("/printers/poll")
    toast.info("Alle Drucker werden abgefragt …")
    setTimeout(() => printers.refetch(), 4000)
  }

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="Alle Drucker auf einen Blick – Probleme stehen oben."
        actions={
          <>
            <Button variant="outline" onClick={refreshAll} disabled={!everything.length}>
              <RefreshCw /> Alle abfragen
            </Button>
            {admin && (
              <Button onClick={() => setAdding(true)}>
                <Plus /> Drucker hinzufügen
              </Button>
            )}
          </>
        }
      />

      {caDays != null && (caDays < 365 || system.data?.ca_rotation !== "none") && (
        <Link
          to="/admin/zertifikate"
          className="mb-4 flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-2.5 text-sm text-amber-800 hover:bg-amber-500/15 dark:text-warning"
        >
          <TriangleAlert className="size-4 shrink-0" />
          {system.data?.ca_rotation !== "none"
            ? "Ein CA-Wechsel ist begonnen und noch nicht abgeschlossen – zu den Zertifikaten."
            : `Die eigene CA läuft in ${caDays} Tagen ab – rechtzeitig unter „Zertifikate“ erneuern.`}
        </Link>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <FilterCard
          active={filter === "all"}
          onClick={() => setFilter("all")}
          label="Drucker gesamt"
          value={counts.all}
          icon={<Printer />}
          tone="bg-primary/15 text-primary"
        />
        <FilterCard
          active={filter === "ok"}
          onClick={() => setFilter("ok")}
          label="Bereit"
          value={counts.ok}
          icon={<CircleCheck />}
          tone="bg-success/12 text-success"
        />
        <FilterCard
          active={filter === "attention"}
          onClick={() => setFilter("attention")}
          label="Warnung / Fehler"
          value={counts.attention}
          icon={<TriangleAlert />}
          tone="bg-warning/15 text-amber-600 dark:text-warning"
        />
        <FilterCard
          active={filter === "offline"}
          onClick={() => setFilter("offline")}
          label="Offline"
          value={counts.offline}
          icon={<WifiOff />}
          tone="bg-destructive/12 text-destructive"
        />
      </div>

      {everything.length > 0 && (
        <div className="mt-6 flex flex-wrap items-center gap-3">
          <div className="relative w-full max-w-sm">
            <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              placeholder="Suchen: Name, IP, Modell, Raum, Nutzer, Seriennummer …"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-9"
            />
          </div>
          <SitePicker printers={everything} value={site} onChange={setSite} />
          {counts.outdated > 0 && (
            <button
              type="button"
              onClick={() => setOnlyOutdated(!onlyOutdated)}
              aria-pressed={onlyOutdated}
              className={cn(
                "inline-flex h-9 items-center gap-1.5 rounded-md border px-3 text-sm transition-colors",
                onlyOutdated
                  ? "border-warning bg-warning/15 text-amber-800 dark:text-warning"
                  : "text-muted-foreground hover:bg-accent",
              )}
            >
              <ArrowUpCircle className="size-4" />
              Firmware-Update verfügbar
              <span className="rounded-full bg-warning/25 px-1.5 text-xs font-semibold tabular-nums">{counts.outdated}</span>
            </button>
          )}
        </div>
      )}

      <div className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {printers.isPending &&
          Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-72 rounded-xl" />)}
        {visible.map((printer) => (
          <PrinterCard key={printer.id} printer={printer} showCustomer={showCustomer} />
        ))}
      </div>

      {printers.isSuccess && everything.length > 0 && all.length === 0 && (
        <p className="py-12 text-center text-sm text-muted-foreground">An diesem Standort sind keine Drucker eingetragen.</p>
      )}
      {printers.isSuccess && all.length > 0 && visible.length === 0 && (
        <p className="py-12 text-center text-sm text-muted-foreground">Keine Drucker passen zu diesem Filter.</p>
      )}

      {printers.isSuccess && everything.length === 0 && (
        <Card className="overflow-hidden">
          <div className="flex flex-col items-center gap-4 px-6 py-16 text-center">
            <div className="flex size-14 items-center justify-center rounded-2xl bg-primary/15 text-primary">
              <Printer className="size-7" />
            </div>
            <div className="space-y-1">
              <h3 className="text-lg font-semibold">Noch keine Drucker</h3>
              <p className="max-w-md text-sm text-muted-foreground">
                {admin
                  ? "Fügen Sie den ersten Drucker per IP-Adresse hinzu. PaperHawk erkennt Hersteller und Modell automatisch."
                  : "Ein Administrator muss zuerst Drucker hinzufügen."}
              </p>
            </div>
            {admin && (
              <Button onClick={() => setAdding(true)}>
                <Plus /> Drucker hinzufügen
              </Button>
            )}
          </div>
        </Card>
      )}

      <PrinterDialog open={adding} onOpenChange={setAdding} />
    </>
  )
}
