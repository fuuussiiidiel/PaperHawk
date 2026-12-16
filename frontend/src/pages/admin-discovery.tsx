import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Loader2, MoreHorizontal, Network, Pause, Pencil, Play, Plus, Radar, Trash2 } from "lucide-react"
import { type FormEvent, useMemo, useState } from "react"
import { Link } from "react-router"
import { toast } from "sonner"

import { CollectorSelect } from "@/components/collector-select"
import { CustomerSelect, useDefaultCustomer, useShowCustomer } from "@/components/customer-select"
import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useSites } from "@/hooks/use-sites"
import { api } from "@/lib/api"
import { useSelectedCustomer } from "@/lib/customer"
import { formatDateTime, formatRelative } from "@/lib/format"
import type { DiscoveryFinding, DiscoveryRange } from "@/lib/types"
import { cn } from "@/lib/utils"

const INTERVALS: [number, string][] = [
  [0, "nur manuell"],
  [6, "alle 6 Stunden"],
  [24, "täglich"],
  [168, "wöchentlich"],
]

function intervalLabel(hours: number) {
  return INTERVALS.find(([h]) => h === hours)?.[1] ?? `alle ${hours} Stunden`
}

function useRanges() {
  return useQuery({
    queryKey: ["discovery", "ranges"],
    queryFn: () => api.get<DiscoveryRange[]>("/discovery/ranges"),
    refetchInterval: (q) => (q.state.data?.some((r) => r.running) ? 1500 : false),
  })
}

function useFindings(poll: boolean) {
  return useQuery({
    queryKey: ["discovery", "findings"],
    queryFn: () => api.get<DiscoveryFinding[]>("/discovery/findings"),
    refetchInterval: poll ? 3000 : false,
  })
}

export function DiscoveryPage() {
  const client = useQueryClient()
  const ranges = useRanges()
  const anyRunning = !!ranges.data?.some((r) => r.running)
  const findings = useFindings(anyRunning)
  const showCustomer = useShowCustomer(useSelectedCustomer())
  const [editing, setEditing] = useState<{ range?: DiscoveryRange } | null>(null)
  const [tab, setTab] = useState<"new" | "known" | "ignored">("new")
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [adopting, setAdopting] = useState(false)
  const invalidate = () => client.invalidateQueries({ queryKey: ["discovery"] })

  const scan = useMutation({
    mutationFn: (r: DiscoveryRange) => api.post<{ detail: string }>(`/discovery/ranges/${r.id}/scan`),
    onSuccess: (res) => {
      toast.info(res.detail)
      invalidate()
    },
    onError: (e) => toast.error(e.message),
  })
  const toggle = useMutation({
    mutationFn: (r: DiscoveryRange) => api.put(`/discovery/ranges/${r.id}`, { ...r, enabled: !r.enabled }),
    onSuccess: invalidate,
  })
  const remove = useMutation({
    mutationFn: (r: DiscoveryRange) => api.delete<void>(`/discovery/ranges/${r.id}`),
    onSuccess: () => {
      toast.success("Netzbereich gelöscht.")
      invalidate()
    },
  })
  const ignore = useMutation({
    mutationFn: (ids: number[]) => api.post<void>(`/discovery/findings/${tab === "ignored" ? "restore" : "ignore"}`, { ids }),
    onSuccess: () => {
      setSelected(new Set())
      invalidate()
    },
  })

  const counts = useMemo(() => {
    const c = { new: 0, known: 0, ignored: 0 }
    for (const f of findings.data ?? []) c[f.status === "adopted" ? "known" : f.status]++
    return c
  }, [findings.data])
  const rows = (findings.data ?? []).filter((f) => (tab === "known" ? f.status === "known" || f.status === "adopted" : f.status === tab))
  const chosen = rows.filter((f) => selected.has(f.id))
  const allChecked = rows.length > 0 && chosen.length === rows.length

  return (
    <>
      <PageHeader
        title="Netzsuche"
        description="Netzbereiche nach Druckern durchsuchen (SNMP, nur lesend) und gefundene Geräte mit einem Klick übernehmen."
        actions={
          <Button onClick={() => setEditing({})}>
            <Plus /> Netzbereich hinzufügen
          </Button>
        }
      />

      {ranges.isPending && <Skeleton className="h-32" />}
      {ranges.isSuccess && ranges.data.length === 0 && (
        <Card>
          <div className="px-6 py-10 text-center text-sm text-muted-foreground">
            Noch kein Netzbereich. Zum Beispiel <span className="font-mono">192.168.10.0/24</span> für das Rathaus anlegen
            und „Jetzt suchen“ klicken.
          </div>
        </Card>
      )}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {ranges.data?.map((r) => (
          <Card key={r.id} className={cn("gap-3", !r.enabled && "opacity-60")}>
            <CardHeader className="flex flex-row items-start justify-between gap-2">
              <div className="min-w-0 space-y-1">
                <CardTitle className="flex items-center gap-2 text-base">
                  <Network className="size-4 shrink-0 text-muted-foreground" />
                  <span className="truncate">{r.name || r.network}</span>
                </CardTitle>
                <CardDescription className="truncate">
                  {[showCustomer ? r.customer_name : "", r.site_label ?? "ohne Standort"].filter(Boolean).join(" · ")}
                </CardDescription>
              </div>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="icon" aria-label="Aktionen">
                    <MoreHorizontal />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onClick={() => setEditing({ range: r })}>
                    <Pencil /> Bearbeiten
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => toggle.mutate(r)}>
                    {r.enabled ? <Pause /> : <Play />} {r.enabled ? "Pausieren" : "Fortsetzen"}
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    variant="destructive"
                    onClick={() => window.confirm(`Netzbereich „${r.name || r.network}“ löschen?`) && remove.mutate(r)}
                  >
                    <Trash2 /> Löschen
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </CardHeader>
            <CardContent className="grid gap-3">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                <span className="font-mono">{r.network}</span>
                <span className="text-muted-foreground">{r.addresses} Adressen</span>
                <span className="text-muted-foreground">{intervalLabel(r.interval_hours)}</span>
                {r.collector_name && <span className="text-muted-foreground">über Sammler „{r.collector_name}“</span>}
              </div>
              {r.running ? (
                <div className="grid gap-1">
                  <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full rounded-full bg-primary transition-all"
                      style={{ width: `${r.running.total ? Math.round((r.running.done / r.running.total) * 100) : 3}%` }}
                    />
                  </div>
                  <div className="text-xs text-muted-foreground">
                    {r.running.done} / {r.running.total} geprüft · {r.running.printers} Drucker gefunden
                  </div>
                </div>
              ) : r.last_result?.error ? (
                <div className="text-sm text-destructive">{r.last_result.error}</div>
              ) : r.last_run_at ? (
                <div className="text-sm text-muted-foreground">
                  {formatRelative(r.last_run_at)}: <span className="text-foreground">{r.last_result?.printers ?? 0} Drucker</span>
                  {(r.last_result?.new ?? 0) > 0 && <span className="font-medium text-primary"> · {r.last_result?.new} neu</span>}
                  {(r.last_result?.moved ?? 0) > 0 && (
                    <span className="font-medium text-sky-700 dark:text-sky-300"> · {r.last_result?.moved} mit neuer Adresse</span>
                  )}{" "}
                  ·{" "}
                  {(r.last_result?.duration_s ?? 0) < 1 ? "unter 1 s" : `${Math.round(r.last_result?.duration_s ?? 0)} s`}
                </div>
              ) : (
                <div className="text-sm text-muted-foreground">noch nicht durchsucht</div>
              )}
              <Button
                variant="outline"
                size="sm"
                className="justify-self-start"
                disabled={!r.enabled || !!r.running || scan.isPending}
                onClick={() => scan.mutate(r)}
              >
                {r.running ? <Loader2 className="animate-spin" /> : <Radar />} {r.running ? "Suche läuft …" : "Jetzt suchen"}
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card className="mt-6 gap-0 pb-0">
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3 pb-4">
          <div>
            <CardTitle className="text-base">Gefundene Drucker</CardTitle>
            <CardDescription>Bereits erfasste Geräte werden an Adresse, Seriennummer oder MAC erkannt.</CardDescription>
          </div>
          <div className="inline-flex rounded-md border p-0.5" role="tablist">
            {(
              [
                ["new", "Neu"],
                ["known", "Bereits erfasst"],
                ["ignored", "Ignoriert"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={tab === key}
                onClick={() => {
                  setTab(key)
                  setSelected(new Set())
                }}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-sm font-medium transition-colors",
                  tab === key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent",
                )}
              >
                {label}
                <span className="text-xs tabular-nums opacity-80">{counts[key]}</span>
              </button>
            ))}
          </div>
        </CardHeader>
        {tab !== "known" && chosen.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 border-y bg-muted/40 px-4 py-2 text-sm">
            <span className="font-medium">{chosen.length} ausgewählt</span>
            {tab === "new" && (
              <Button size="sm" onClick={() => setAdopting(true)}>
                <Plus /> Übernehmen
              </Button>
            )}
            <Button size="sm" variant="outline" onClick={() => ignore.mutate(chosen.map((f) => f.id))}>
              {tab === "ignored" ? "Wieder anzeigen" : "Ignorieren"}
            </Button>
          </div>
        )}
        <CardContent className="px-0">
          {rows.length === 0 ? (
            <p className="px-6 pb-6 text-sm text-muted-foreground">
              {tab === "new" ? "Keine neuen Drucker gefunden." : tab === "known" ? "Noch keine." : "Nichts ignoriert."}
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  {tab !== "known" && (
                    <TableHead className="w-10 pl-4">
                      <input
                        type="checkbox"
                        aria-label="Alle auswählen"
                        className="size-4 accent-primary"
                        checked={allChecked}
                        onChange={() => setSelected(allChecked ? new Set() : new Set(rows.map((f) => f.id)))}
                      />
                    </TableHead>
                  )}
                  <TableHead className={tab === "known" ? "pl-4" : ""}>Adresse</TableHead>
                  <TableHead>Gerät</TableHead>
                  <TableHead className="hidden lg:table-cell">Seriennummer / MAC</TableHead>
                  <TableHead className="hidden md:table-cell">Bereich</TableHead>
                  <TableHead className="pr-4">Zuletzt gesehen</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((f) => (
                  <TableRow key={f.id} data-state={selected.has(f.id) ? "selected" : undefined}>
                    {tab !== "known" && (
                      <TableCell className="pl-4">
                        <input
                          type="checkbox"
                          aria-label={`${f.host} auswählen`}
                          className="size-4 accent-primary"
                          checked={selected.has(f.id)}
                          onChange={() => {
                            const next = new Set(selected)
                            if (next.has(f.id)) next.delete(f.id)
                            else next.add(f.id)
                            setSelected(next)
                          }}
                        />
                      </TableCell>
                    )}
                    <TableCell className={cn("font-mono text-sm", tab === "known" && "pl-4")}>{f.host}</TableCell>
                    <TableCell className="whitespace-normal">
                      <div className="font-medium">{f.model ?? "unbekanntes Modell"}</div>
                      <div className="text-xs text-muted-foreground">
                        {[f.vendor, f.sys_name, f.firmware && `Firmware ${f.firmware}`].filter(Boolean).join(" · ")}
                      </div>
                      {f.printer_id && (
                        <Link to={`/drucker/${f.printer_id}`} className="text-xs text-primary underline-offset-2 hover:underline">
                          zum Drucker
                        </Link>
                      )}
                    </TableCell>
                    <TableCell className="hidden font-mono text-xs lg:table-cell">
                      <div>{f.serial ?? "–"}</div>
                      <div className="text-muted-foreground">{f.mac ?? ""}</div>
                    </TableCell>
                    <TableCell className="hidden text-sm md:table-cell">
                      {showCustomer && <div className="text-xs font-medium">{f.customer_name}</div>}
                      <div className="text-muted-foreground">{f.range_name ?? "–"}</div>
                    </TableCell>
                    <TableCell className="pr-4 text-xs text-muted-foreground" title={formatDateTime(f.last_seen)}>
                      {formatRelative(f.last_seen)}
                      {f.status === "adopted" && (
                        <Badge variant="secondary" className="ml-2">
                          übernommen
                        </Badge>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="max-h-[92svh] overflow-y-auto sm:max-w-lg">
          {editing && <RangeForm range={editing.range} onDone={() => setEditing(null)} />}
        </DialogContent>
      </Dialog>
      <Dialog open={adopting} onOpenChange={setAdopting}>
        <DialogContent className="sm:max-w-md">
          {adopting && (
            <AdoptForm
              findings={chosen}
              onDone={() => {
                setAdopting(false)
                setSelected(new Set())
              }}
            />
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}

function RangeForm({ range, onDone }: { range?: DiscoveryRange; onDone: () => void }) {
  const client = useQueryClient()
  const sites = useSites()
  const defaultCustomer = useDefaultCustomer(useSelectedCustomer())
  const [customerId, setCustomerId] = useState<number | null>(range?.customer_id ?? defaultCustomer)
  const [siteId, setSiteId] = useState<number | null>(range?.site_id ?? null)
  const [collectorId, setCollectorId] = useState<number | null>(range?.collector_id ?? null)
  const [form, setForm] = useState({
    name: range?.name ?? "",
    network: range?.network ?? "",
    exclude: range?.exclude ?? "",
    interval_hours: range?.interval_hours ?? 0,
    enabled: range?.enabled ?? true,
  })
  const customerSites = (sites.data ?? []).filter((s) => s.customer_id === customerId)

  const save = useMutation({
    mutationFn: () => {
      const body = { ...form, customer_id: customerId, site_id: siteId, collector_id: collectorId }
      return range ? api.put<DiscoveryRange>(`/discovery/ranges/${range.id}`, body) : api.post<DiscoveryRange>("/discovery/ranges", body)
    },
    onSuccess: (saved) => {
      toast.success(range ? "Netzbereich gespeichert." : `Netzbereich angelegt – ${saved.addresses} Adressen.`)
      client.invalidateQueries({ queryKey: ["discovery"] })
      onDone()
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{range ? "Netzbereich bearbeiten" : "Netzbereich hinzufügen"}</DialogTitle>
        <DialogDescription>
          PaperHawk fragt jede Adresse per SNMP (nur lesend) ab – mit den SNMP-Zugängen dieses Kunden und den gemeinsamen.
        </DialogDescription>
      </DialogHeader>
      <CustomerSelect
        id="d-customer"
        value={customerId}
        onChange={(v) => {
          setCustomerId(v)
          setSiteId(null)
          setCollectorId(null)
        }}
      />
      <CollectorSelect id="d-collector" label="Suche über" customerId={customerId} value={collectorId} onChange={setCollectorId} />
      <div className="grid gap-2">
        <Label>Standort für übernommene Drucker</Label>
        <Select value={siteId ? String(siteId) : "none"} onValueChange={(v) => setSiteId(v === "none" ? null : Number(v))}>
          <SelectTrigger className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="none">beim Übernehmen wählen</SelectItem>
            {customerSites.map((s) => (
              <SelectItem key={s.id} value={String(s.id)}>
                {s.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <FormField id="d-name" label="Bezeichnung (optional)" placeholder="z. B. Rathaus Verwaltungsnetz" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
      <FormField
        id="d-network"
        label="Netz oder Bereich *"
        required
        placeholder="192.168.10.0/24"
        hint="CIDR (192.168.10.0/24), Bereich (192.168.10.20-192.168.10.80 oder 192.168.10.20-80), mehrere durch Komma. Höchstens 4096 Adressen."
        value={form.network}
        onChange={(e) => setForm({ ...form, network: e.target.value })}
      />
      <FormField
        id="d-exclude"
        label="Nicht abfragen (optional)"
        placeholder="z. B. 192.168.10.1, 192.168.10.200-254"
        hint="Router, Server oder empfindliche Geräte ausnehmen."
        value={form.exclude}
        onChange={(e) => setForm({ ...form, exclude: e.target.value })}
      />
      <div className="grid gap-2">
        <Label>Automatisch suchen</Label>
        <Select value={String(form.interval_hours)} onValueChange={(v) => setForm({ ...form, interval_hours: Number(v) })}>
          <SelectTrigger className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {INTERVALS.map(([h, label]) => (
              <SelectItem key={h} value={String(h)}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="flex items-center justify-between rounded-md border px-3 py-2">
        <Label htmlFor="d-enabled">Aktiv</Label>
        <Switch id="d-enabled" checked={form.enabled} onCheckedChange={(v) => setForm({ ...form, enabled: v })} />
      </div>
      <FormError error={save.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Abbrechen
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />}
          Speichern
        </Button>
      </DialogFooter>
    </form>
  )
}

function AdoptForm({ findings, onDone }: { findings: DiscoveryFinding[]; onDone: () => void }) {
  const client = useQueryClient()
  const sites = useSites()
  const customers = new Set(findings.map((f) => f.customer_id))
  const missingDefault = findings.some((f) => !f.default_site_id)
  const [siteId, setSiteId] = useState<number | null>(null)
  const options = (sites.data ?? []).filter((s) => customers.has(s.customer_id))

  const adopt = useMutation({
    mutationFn: () =>
      api.post<{ adopted: { host: string }[]; failed: { host: string; detail: string }[] }>("/discovery/findings/adopt", {
        ids: findings.map((f) => f.id),
        site_id: siteId,
      }),
    onSuccess: (res) => {
      if (res.adopted.length) toast.success(`${res.adopted.length} Drucker übernommen und abgefragt.`)
      for (const f of res.failed) toast.error(`${f.host}: ${f.detail}`)
      client.invalidateQueries({ queryKey: ["discovery"] })
      client.invalidateQueries({ queryKey: ["printers"] })
      onDone()
    },
  })

  return (
    <div className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{findings.length} Drucker übernehmen</DialogTitle>
        <DialogDescription>
          Die Drucker werden angelegt und sofort abgefragt. Name, Etage, Raum und Nutzer lassen sich danach am Drucker
          ergänzen.
        </DialogDescription>
      </DialogHeader>
      {customers.size > 1 ? (
        <p className="text-sm text-muted-foreground">
          Die Auswahl gehört zu mehreren Kunden – es wird jeweils der Standort des Netzbereichs verwendet.
        </p>
      ) : (
        <div className="grid gap-2">
          <Label>Standort</Label>
          <Select value={siteId ? String(siteId) : "default"} onValueChange={(v) => setSiteId(v === "default" ? null : Number(v))}>
            <SelectTrigger className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="default" disabled={missingDefault}>
                Standort des Netzbereichs{missingDefault ? " (nicht festgelegt)" : ""}
              </SelectItem>
              {options.map((s) => (
                <SelectItem key={s.id} value={String(s.id)}>
                  {s.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}
      <FormError error={adopt.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Abbrechen
        </Button>
        <Button
          disabled={adopt.isPending || (missingDefault && siteId === null && customers.size === 1)}
          onClick={() => adopt.mutate()}
        >
          {adopt.isPending && <Loader2 className="animate-spin" />}
          Übernehmen
        </Button>
      </DialogFooter>
    </div>
  )
}
