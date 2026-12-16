import { ArrowUpDown, Plus, Search } from "lucide-react"
import { useMemo, useState } from "react"
import { useNavigate } from "react-router"

import { PageHeader } from "@/components/page-header"
import { FirmwareHint } from "@/components/printers/firmware-badge"
import { PrinterDialog } from "@/components/printers/printer-dialog"
import { StateBadge } from "@/components/printers/state"
import { supplyColor } from "@/components/printers/supply-bar"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useShowCustomer } from "@/components/customer-select"
import { useMe } from "@/hooks/use-auth"
import { useSelectedCustomer } from "@/lib/customer"
import { isAdmin } from "@/lib/roles"
import { usePrinters } from "@/hooks/use-printers"
import { formatNumber, formatPageSplit, formatRelative } from "@/lib/format"
import type { PrinterSummary } from "@/lib/types"

type SortKey = "display_name" | "host" | "model" | "location" | "firmware" | "page_count" | "state"

function MiniSupplies({ printer }: { printer: PrinterSummary }) {
  const supplies = printer.supplies.filter((s) => s.kind !== "Auffangbehälter").slice(0, 5)
  if (!supplies.length) return <span className="text-muted-foreground">–</span>
  return (
    <div className="flex items-end gap-1" title={supplies.map((s) => `${s.description}: ${s.percent ?? "?"} %`).join("\n")}>
      {supplies.map((s) => (
        <div key={s.index} className="flex h-6 w-2 items-end overflow-hidden rounded-sm bg-muted">
          <div
            className="w-full rounded-sm bg-primary"
            style={{
              height: `${s.percent ?? (s.state === "some_remaining" ? 50 : 0)}%`,
              opacity: s.percent === null ? 0.35 : 1,
              ...(supplyColor(s) ? { backgroundColor: supplyColor(s)! } : {}),
            }}
          />
        </div>
      ))}
    </div>
  )
}

export function PrintersPage() {
  const { data: me } = useMe()
  const printers = usePrinters()
  const navigate = useNavigate()
  const [search, setSearch] = useState("")
  const [sort, setSort] = useState<{ key: SortKey; asc: boolean }>({ key: "location", asc: true })
  const [adding, setAdding] = useState(false)
  const showCustomer = useShowCustomer(useSelectedCustomer())

  const rows = useMemo(() => {
    const term = search.trim().toLowerCase()
    const list = (printers.data ?? []).filter((p) =>
      !term
        ? true
        : [p.display_name, p.host, p.model, p.location, p.user_name, p.serial, p.firmware, p.mac]
            .filter(Boolean)
            .some((v) => v!.toLowerCase().includes(term)),
    )
    return list.sort((a, b) => {
      const va = a[sort.key] ?? ""
      const vb = b[sort.key] ?? ""
      const cmp = typeof va === "number" && typeof vb === "number" ? va - vb : String(va).localeCompare(String(vb), "de", { numeric: true })
      return sort.asc ? cmp : -cmp
    })
  }, [printers.data, search, sort])

  const head = (key: SortKey, label: string, className = "") => (
    <TableHead className={className}>
      <button
        type="button"
        className="inline-flex items-center gap-1 hover:text-foreground"
        onClick={() => setSort({ key, asc: sort.key === key ? !sort.asc : true })}
      >
        {label}
        <ArrowUpDown className="size-3 opacity-50" />
      </button>
    </TableHead>
  )

  return (
    <>
      <PageHeader
        title="Drucker"
        description={`${printers.data?.length ?? 0} Drucker werden überwacht.`}
        actions={
          isAdmin(me) && (
            <Button onClick={() => setAdding(true)}>
              <Plus /> Drucker hinzufügen
            </Button>
          )
        }
      />
      <div className="relative mb-4 max-w-sm">
        <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          placeholder="Suchen: Name, IP, Modell, Seriennummer, MAC …"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="pl-9"
        />
      </div>
      <Card className="py-0">
        <Table>
          <TableHeader>
            <TableRow>
              {head("state", "Status", "pl-4")}
              {head("display_name", "Name")}
              {head("host", "Adresse", "hidden md:table-cell")}
              {head("location", "Standort", "hidden lg:table-cell")}
              <TableHead>Verbrauch</TableHead>
              {head("firmware", "Firmware", "hidden md:table-cell")}
              {head("page_count", "Seiten", "hidden sm:table-cell text-right")}
              <TableHead className="hidden pr-4 2xl:table-cell">Abfrage</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {printers.isPending && (
              <TableRow>
                <TableCell colSpan={8} className="pl-4">
                  <Skeleton className="h-8 w-full" />
                </TableCell>
              </TableRow>
            )}
            {rows.map((p) => (
              <TableRow key={p.id} className="cursor-pointer" onClick={() => navigate(`/drucker/${p.id}`)}>
                <TableCell className="pl-4">
                  <StateBadge state={p.state} />
                </TableCell>
                <TableCell>
                  <div className="font-medium">{p.display_name}</div>
                  <div className="text-xs text-muted-foreground">{p.model}</div>
                </TableCell>
                <TableCell className="hidden font-mono text-xs md:table-cell">{p.host}</TableCell>
                <TableCell className="hidden text-sm lg:table-cell">
                  {showCustomer && p.customer && <div className="text-xs font-medium">{p.customer.name}</div>}
                  <div>{p.location || <span className="text-amber-700 dark:text-warning">Standort fehlt</span>}</div>
                  {p.user_name && <div className="text-xs text-muted-foreground">{p.user_name}</div>}
                </TableCell>
                <TableCell>
                  <MiniSupplies printer={p} />
                </TableCell>
                <TableCell className="hidden text-sm md:table-cell">
                  <span className="inline-flex items-center gap-1.5">
                    {p.firmware ?? "–"}
                    <FirmwareHint status={p.firmware_status} target={p.firmware_target} />
                  </span>
                </TableCell>
                <TableCell className="hidden text-right tabular-nums sm:table-cell">
                  <div>{formatNumber(p.page_count)}</div>
                  {p.page_count_color !== null && (
                    <div className="text-xs whitespace-nowrap text-muted-foreground">
                      {formatPageSplit(p.page_count_mono, p.page_count_color)}
                    </div>
                  )}
                </TableCell>
                <TableCell className="hidden pr-4 text-xs text-muted-foreground 2xl:table-cell">
                  {formatRelative(p.last_poll_at)}
                </TableCell>
              </TableRow>
            ))}
            {printers.isSuccess && rows.length === 0 && (
              <TableRow>
                <TableCell colSpan={8} className="py-10 text-center text-muted-foreground">
                  {printers.data.length ? "Keine Treffer." : "Noch keine Drucker eingetragen."}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </Card>
      <PrinterDialog open={adding} onOpenChange={setAdding} />
    </>
  )
}
