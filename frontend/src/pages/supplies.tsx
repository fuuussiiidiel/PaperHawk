import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Check, ClipboardCopy, Clock, Package, PackageCheck, Pencil, Search, Undo2 } from "lucide-react"
import { type FormEvent, useMemo, useState } from "react"
import { Link } from "react-router"
import { toast } from "sonner"

import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
import { SupplyBar } from "@/components/printers/supply-bar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { Label } from "@/components/ui/label"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useMe } from "@/hooks/use-auth"
import { isAdmin, isSuperadmin } from "@/lib/roles"
import { api } from "@/lib/api"
import { useShowCustomer } from "@/components/customer-select"
import { useSelectedCustomer } from "@/lib/customer"
import { formatDateTime } from "@/lib/format"
import type { SupplyRow } from "@/lib/types"
import { cn } from "@/lib/utils"

export function useSupplySummary() {
  return useQuery({
    queryKey: ["supplies", "summary"],
    queryFn: () => api.get<{ alerts: number; open: number; empty: number }>("/supplies/summary"),
    refetchInterval: 60_000,
  })
}

function daysLabel(days: number | null): string {
  if (days === null) return "–"
  if (days <= 0) return "jetzt"
  if (days === 1) return "ca. 1 Tag"
  if (days > 365) return "> 1 Jahr"
  return `ca. ${days} Tage`
}

export function SuppliesPage() {
  const { data: me } = useMe()
  const client = useQueryClient()
  const supplies = useQuery({ queryKey: ["supplies"], queryFn: () => api.get<SupplyRow[]>("/supplies"), refetchInterval: 60_000 })
  const [search, setSearch] = useState("")
  const [showOrdered, setShowOrdered] = useState(true)
  const [editPart, setEditPart] = useState<SupplyRow | null>(null)
  const canEditParts = isAdmin(me) // eigene Kunden; gemeinsame Vorgabe nur Oberadmin (im Dialog)
  const showCustomer = useShowCustomer(useSelectedCustomer())

  const invalidate = () => {
    client.invalidateQueries({ queryKey: ["supplies"] })
  }
  const order = useMutation({
    mutationFn: (row: SupplyRow) =>
      row.order
        ? api.delete<void>(`/supplies/orders/${row.printer_id}/${encodeURIComponent(row.index)}`)
        : api.post<void>("/supplies/orders", { printer_id: row.printer_id, supply_index: row.index }),
    onSuccess: (_, row) => {
      toast.success(row.order ? "Markierung entfernt." : "Als bestellt markiert – entfällt automatisch nach dem Wechsel.")
      invalidate()
    },
    onError: (e) => toast.error(e.message),
  })

  const rows = useMemo(() => {
    const term = search.trim().toLowerCase()
    return (supplies.data ?? [])
      .filter((r) => showOrdered || !r.order)
      .filter((r) =>
        !term
          ? true
          : [r.printer_name, r.host, r.location, r.user_name, r.model, r.description, r.part_number]
              .filter(Boolean)
              .some((v) => v!.toLowerCase().includes(term)),
      )
  }, [supplies.data, search, showOrdered])

  const open = (supplies.data ?? []).filter((r) => !r.order)

  function copyOrderList() {
    // nach Bestellnummer zusammenfassen
    const groups = new Map<string, { count: number; places: string[] }>()
    for (const r of open) {
      const key = r.part_number ? r.part_number : `${r.description ?? "?"} (${r.model ?? "?"}) – Bestellnummer fehlt`
      const entry = groups.get(key) ?? { count: 0, places: [] }
      entry.count += 1
      entry.places.push([r.customer_name, r.printer_name, r.location].filter(Boolean).join(", "))
      groups.set(key, entry)
    }
    const lines = [...groups.entries()]
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([part, e]) => `${e.count} × ${part}   (${e.places.join("; ")})`)
    const text = `Bestellliste Druckerverbrauchsmaterial – ${new Date().toLocaleDateString("de-DE")}\n\n${lines.join("\n")}\n`
    navigator.clipboard
      .writeText(text)
      .then(() => toast.success(`Bestellliste mit ${open.length} Position(en) kopiert.`))
      .catch(() => toast.error("Kopieren nicht möglich – bitte Text manuell markieren."))
  }

  return (
    <>
      <PageHeader
        title="Verbrauchsmaterial"
        description="Alles unter der Warnschwelle – mit Bestellnummer und geschätzter Restlaufzeit."
        actions={
          <Button onClick={copyOrderList} disabled={open.length === 0}>
            <ClipboardCopy /> Bestellliste kopieren ({open.length})
          </Button>
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-4">
        <div className="relative w-full max-w-sm">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            placeholder="Suchen: Drucker, Standort, Nutzer, Bestellnummer …"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="pl-9"
          />
        </div>
        <div className="flex items-center gap-2">
          <Switch id="show-ordered" checked={showOrdered} onCheckedChange={setShowOrdered} />
          <Label htmlFor="show-ordered" className="font-normal">
            bereits bestellte anzeigen
          </Label>
        </div>
      </div>

      <Card className="py-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-4">Drucker</TableHead>
              <TableHead className="min-w-56">Verbrauchsmaterial</TableHead>
              <TableHead>Bestellnummer</TableHead>
              <TableHead className="hidden md:table-cell">Reicht noch</TableHead>
              <TableHead className="pr-4 text-right">Bestellung</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {supplies.isPending && (
              <TableRow>
                <TableCell colSpan={5} className="pl-4">
                  <Skeleton className="h-8 w-full" />
                </TableCell>
              </TableRow>
            )}
            {rows.map((r) => (
              <TableRow key={`${r.printer_id}-${r.index}`} className={cn(r.order && "opacity-60")}>
                <TableCell className="min-w-48 pl-4 align-top whitespace-normal">
                  <Link to={`/drucker/${r.printer_id}`} className="font-medium hover:underline">
                    {r.printer_name}
                  </Link>
                  <div className="text-xs text-muted-foreground">
                    {[showCustomer ? r.customer_name : "", r.location || r.host, r.user_name].filter(Boolean).join(" · ")}
                  </div>
                </TableCell>
                <TableCell className="align-top">
                  <SupplyBar
                    supply={{
                      index: r.index,
                      description: r.description,
                      type: r.type,
                      kind: r.kind,
                      color: r.color,
                      percent: r.percent,
                      state: r.state,
                      level: null,
                      max_capacity: null,
                    }}
                    compact
                  />
                  <div className="mt-1 text-xs text-muted-foreground">{r.model}</div>
                </TableCell>
                <TableCell className="align-top">
                  <div className="flex items-center gap-1.5">
                    {r.part_number ? (
                      <button
                        type="button"
                        className="rounded bg-muted px-1.5 py-0.5 font-mono text-sm font-medium hover:bg-accent"
                        title="In die Zwischenablage kopieren"
                        onClick={() =>
                          navigator.clipboard.writeText(r.part_number!).then(() => toast.success(`${r.part_number} kopiert.`))
                        }
                      >
                        {r.part_number}
                      </button>
                    ) : (
                      <span className="text-sm text-amber-700 dark:text-warning">fehlt</span>
                    )}
                    {canEditParts && r.model && (
                      <Button variant="ghost" size="icon" className="size-7" aria-label="Bestellnummer bearbeiten" onClick={() => setEditPart(r)}>
                        <Pencil className="size-3.5" />
                      </Button>
                    )}
                  </div>
                  {r.part_number && (
                    <div className="mt-0.5 text-xs text-muted-foreground">
                      {{ auto: "aus der Bezeichnung", customer: "eigene Angabe", shared: "gemeinsame Vorgabe" }[
                        r.part_source ?? "auto"
                      ] ?? ""}
                      {r.part_notes && ` · ${r.part_notes}`}
                    </div>
                  )}
                </TableCell>
                <TableCell className="hidden align-top md:table-cell">
                  <span className={cn("inline-flex items-center gap-1 text-sm", r.days_left !== null && r.days_left <= 7 && "font-medium text-destructive")}>
                    <Clock className="size-3.5 text-muted-foreground" />
                    {r.state === "empty" ? "leer" : daysLabel(r.days_left)}
                  </span>
                </TableCell>
                <TableCell className="pr-4 text-right align-top">
                  {r.order ? (
                    <div className="inline-flex flex-col items-end gap-1">
                      <Badge variant="secondary" className="gap-1">
                        <PackageCheck className="size-3.5" /> bestellt
                      </Badge>
                      <span className="text-xs text-muted-foreground">
                        {formatDateTime(r.order.ordered_at)} · {r.order.ordered_by}
                      </span>
                      <button
                        type="button"
                        className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
                        onClick={() => order.mutate(r)}
                      >
                        <Undo2 className="size-3" /> zurücknehmen
                      </button>
                    </div>
                  ) : (
                    <Button variant="outline" size="sm" onClick={() => order.mutate(r)} disabled={order.isPending}>
                      <Check /> Bestellt
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
            {supplies.isSuccess && rows.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="py-14 text-center">
                  <Package className="mx-auto mb-2 size-8 text-success" />
                  <div className="font-medium">Alles im grünen Bereich</div>
                  <div className="text-sm text-muted-foreground">Kein Verbrauchsmaterial unter der Warnschwelle.</div>
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </Card>
      <p className="mt-3 text-xs text-muted-foreground">
        Warnschwelle unter Verwaltung → Einstellungen. „Reicht noch“ wird aus dem Verbrauch seit dem letzten Wechsel
        geschätzt. Die Markierung „bestellt“ entfällt automatisch, sobald der Füllstand wieder steigt.
      </p>

      <Dialog open={!!editPart} onOpenChange={(o) => !o && setEditPart(null)}>
        <DialogContent className="sm:max-w-md">{editPart && <PartForm row={editPart} onDone={() => { setEditPart(null); invalidate() }} />}</DialogContent>
      </Dialog>
    </>
  )
}

function PartForm({ row, onDone }: { row: SupplyRow; onDone: () => void }) {
  const { data: me } = useMe()
  // Bestellnummern gelten je Kunde; der Oberadmin kann zusätzlich eine Vorgabe für alle Kunden setzen
  const [scope, setScope] = useState<"customer" | "shared">(row.part_source === "shared" ? "shared" : "customer")
  const initial = (s: "customer" | "shared") =>
    row.part_source === s ? { part: row.part_number ?? "", notes: row.part_notes } : { part: "", notes: "" }
  const [part, setPart] = useState(initial(scope).part)
  const [notes, setNotes] = useState(initial(scope).notes)
  function switchScope(next: "customer" | "shared") {
    setScope(next)
    setPart(initial(next).part)
    setNotes(initial(next).notes)
  }
  const save = useMutation({
    mutationFn: () =>
      api.put<void>("/supplies/parts", {
        customer_id: scope === "customer" ? row.customer_id : null,
        model: row.model,
        supply: row.description,
        part_number: part,
        notes,
      }),
    onSuccess: () => {
      toast.success(
        part
          ? scope === "customer"
            ? `Bestellnummer gespeichert – gilt für dieses Modell bei ${row.customer_name}.`
            : "Vorgabe gespeichert – gilt bei allen Kunden ohne eigene Angabe."
          : "Angabe gelöscht.",
      )
      onDone()
    },
    onError: (e) => toast.error(e.message),
  })
  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Bestellnummer</DialogTitle>
        <DialogDescription>
          {row.description} · {row.model}. Gilt für alle Drucker dieses Modells{" "}
          {scope === "customer" ? `bei ${row.customer_name}` : "bei allen Kunden ohne eigene Angabe"}.
        </DialogDescription>
      </DialogHeader>
      {isSuperadmin(me) && (
        <div className="inline-flex rounded-md border p-0.5" role="tablist">
          {(
            [
              ["customer", `nur ${row.customer_name}`],
              ["shared", "Vorgabe für alle Kunden"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              title={label}
              aria-selected={scope === key}
              onClick={() => switchScope(key)}
              className={cn(
                "flex-1 truncate rounded px-3 py-1.5 text-sm font-medium transition-colors",
                scope === key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent",
              )}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      <FormField
        id="part-number"
        label="Bestellnummer"
        autoFocus
        placeholder={row.part_number && row.part_source !== scope ? `sonst: ${row.part_number}` : "z. B. TN-2420"}
        hint={
          scope === "customer"
            ? "Leer lassen = gemeinsame Vorgabe bzw. automatisch aus der Bezeichnung."
            : "Leer lassen = automatisch aus der Bezeichnung (falls erkennbar)."
        }
        value={part}
        onChange={(e) => setPart(e.target.value)}
      />
      <FormField id="part-notes" label="Notiz (optional)" placeholder="z. B. Lieferant, Preis, Alternativartikel" value={notes} onChange={(e) => setNotes(e.target.value)} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Abbrechen
        </Button>
        <Button type="submit" disabled={save.isPending}>
          Speichern
        </Button>
      </DialogFooter>
    </form>
  )
}
