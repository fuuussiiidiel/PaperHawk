import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Building2, Loader2, MapPin, MoreHorizontal, Pencil, Plus, Trash2 } from "lucide-react"
import { type FormEvent, useState } from "react"
import { toast } from "sonner"

import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
import { CustomerSelect, useDefaultCustomer, useShowCustomer } from "@/components/customer-select"
import { assignPolicy, PolicySelect } from "@/components/security/policy-select"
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
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useCustomers } from "@/hooks/use-customers"
import { useSites } from "@/hooks/use-sites"
import { useSelectedCustomer } from "@/lib/customer"
import { api } from "@/lib/api"
import type { Site } from "@/lib/types"

export function useSaveSite() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({
      id,
      body,
    }: {
      id?: number
      body: { customer_id: number | null; city: string; building: string; notes: string }
    }) =>
      id ? api.patch<Site>(`/sites/${id}`, body) : api.post<Site>("/sites", body),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["sites"] })
      client.invalidateQueries({ queryKey: ["printers"] })
    },
  })
}

/** Dialog-Inhalt zum Anlegen/Bearbeiten eines Standorts (auch aus dem Drucker-Dialog heraus nutzbar). */
export function SiteForm({
  site,
  onDone,
  customerId,
}: {
  site?: Site
  onDone: (saved?: Site) => void
  customerId?: number | null // Vorbelegung (z. B. aus dem Drucker-Dialog)
}) {
  const save = useSaveSite()
  const client = useQueryClient()
  const customers = useCustomers()
  const defaultCustomer = useDefaultCustomer(useSelectedCustomer())
  const [customer, setCustomer] = useState<number | null>(site?.customer_id ?? customerId ?? defaultCustomer)
  const [form, setForm] = useState({ city: site?.city ?? "", building: site?.building ?? "", notes: site?.notes ?? "" })
  const [customerError, setCustomerError] = useState(false)
  const [policyId, setPolicyId] = useState<number | null>(site?.security_policy_id ?? null)
  function submit(event: FormEvent) {
    event.preventDefault()
    event.stopPropagation()
    if (customer === null) {
      setCustomerError(true)
      return
    }
    save.mutate(
      { id: site?.id, body: { ...form, customer_id: customer } },
      {
        onSuccess: async (saved) => {
          try {
            await assignPolicy("site", saved.id, site?.security_policy_id ?? null, policyId)
            client.invalidateQueries({ queryKey: ["security"] })
            client.invalidateQueries({ queryKey: ["sites"] })
          } catch {
            toast.error("Die Sicherheitsrichtlinie konnte nicht zugeordnet werden.")
          }
          toast.success(site ? "Standort gespeichert." : `Standort „${saved.label}“ angelegt.`)
          onDone(saved)
        },
      },
    )
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{site ? "Standort bearbeiten" : "Standort anlegen"}</DialogTitle>
        <DialogDescription>Ein Standort ist Ort + Gebäude. Etage, Raum und Nutzer stehen am Drucker.</DialogDescription>
      </DialogHeader>
      {(customers.data?.filter((c) => c.editable).length ?? 0) > 1 && (
        <div className="grid gap-1">
          <CustomerSelect
            id="site-customer"
            value={customer}
            onChange={(v) => {
              setCustomer(v)
              setCustomerError(false)
            }}
            disabled={!!site && site.printers > 0}
          />
          {customerError && <p className="text-sm text-destructive">Bitte einen Kunden auswählen.</p>}
          {site && site.printers > 0 && (
            <p className="text-xs text-muted-foreground">Ein Standort mit Druckern bleibt beim Kunden.</p>
          )}
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField
          id="site-city"
          label="Ort *"
          required
          autoFocus
          placeholder="z. B. Musterstadt"
          value={form.city}
          onChange={(e) => setForm({ ...form, city: e.target.value })}
        />
        <FormField
          id="site-building"
          label="Gebäude *"
          required
          placeholder="z. B. Rathaus"
          value={form.building}
          onChange={(e) => setForm({ ...form, building: e.target.value })}
        />
      </div>
      <FormField
        id="site-notes"
        label="Notiz (optional)"
        placeholder="z. B. Adresse, Ansprechpartner"
        value={form.notes}
        onChange={(e) => setForm({ ...form, notes: e.target.value })}
      />
      <PolicySelect
        id="site-policy"
        value={policyId}
        onChange={setPolicyId}
        customerId={customer}
        inheritLabel="vom Kunden bzw. global übernehmen"
      />
      <FormError error={save.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={() => onDone()}>
          Abbrechen
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />}
          {site ? "Speichern" : "Anlegen"}
        </Button>
      </DialogFooter>
    </form>
  )
}

export function SitesPage() {
  const sites = useSites()
  const client = useQueryClient()
  const [editing, setEditing] = useState<{ site?: Site } | null>(null)
  const remove = useMutation({
    mutationFn: (site: Site) => api.delete<void>(`/sites/${site.id}`),
    onSuccess: () => {
      toast.success("Standort gelöscht.")
      client.invalidateQueries({ queryKey: ["sites"] })
    },
    onError: (e) => toast.error(e.message),
  })

  const showCustomer = useShowCustomer(useSelectedCustomer())
  // nach Kunde und Ort gruppieren
  const sorted = [...(sites.data ?? [])].sort(
    (a, b) => a.customer_name.localeCompare(b.customer_name, "de") || a.city.localeCompare(b.city, "de"),
  )
  const groups = new Map<string, Site[]>()
  for (const site of sorted) {
    const key = `${site.customer_id}|${site.city}`
    groups.set(key, [...(groups.get(key) ?? []), site])
  }

  return (
    <>
      <PageHeader
        title="Standorte"
        description="Orte und Gebäude je Kunde. Zugangsdaten lassen sich je Standort hinterlegen."
        actions={
          <Button onClick={() => setEditing({})}>
            <Plus /> Standort anlegen
          </Button>
        }
      />
      <Card className="py-0">
        <Table>
          <TableHeader>
            <TableRow>
              {showCustomer && <TableHead className="pl-4">Kunde</TableHead>}
              <TableHead className={showCustomer ? "" : "pl-4"}>Ort</TableHead>
              <TableHead>Gebäude</TableHead>
              <TableHead className="text-right">Drucker</TableHead>
              <TableHead className="text-right">Zugangsdaten</TableHead>
              <TableHead className="hidden md:table-cell">Notiz</TableHead>
              <TableHead className="w-12" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {sites.isPending && (
              <TableRow>
                <TableCell colSpan={showCustomer ? 7 : 6} className="pl-4">
                  <Skeleton className="h-8 w-full" />
                </TableCell>
              </TableRow>
            )}
            {[...groups.values()].map((list, g, all) =>
              list.map((site, i) => (
                <TableRow key={site.id}>
                  {showCustomer && (
                    <TableCell className="pl-4 font-medium">
                      {i === 0 && (g === 0 || all[g - 1][0].customer_id !== site.customer_id) ? site.customer_name : ""}
                    </TableCell>
                  )}
                  <TableCell className={showCustomer ? "" : "pl-4"}>
                    {i === 0 && (
                      <span className="inline-flex items-center gap-1.5 font-medium">
                        <MapPin className="size-3.5 text-muted-foreground" /> {site.city}
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    <span className="inline-flex items-center gap-1.5">
                      <Building2 className="size-3.5 text-muted-foreground" /> {site.building}
                    </span>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{site.printers}</TableCell>
                  <TableCell className="text-right tabular-nums">{site.credentials}</TableCell>
                  <TableCell className="hidden max-w-xs truncate text-sm text-muted-foreground md:table-cell">
                    {site.notes || "–"}
                  </TableCell>
                  <TableCell className="pr-4 text-right">
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button variant="ghost" size="icon" aria-label="Aktionen">
                          <MoreHorizontal />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuItem onClick={() => setEditing({ site })}>
                          <Pencil /> Bearbeiten
                        </DropdownMenuItem>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem variant="destructive" onClick={() => remove.mutate(site)}>
                          <Trash2 /> Löschen
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </TableCell>
                </TableRow>
              )),
            )}
            {sites.isSuccess && sites.data.length === 0 && (
              <TableRow>
                <TableCell colSpan={showCustomer ? 7 : 6} className="py-10 text-center text-muted-foreground">
                  Noch keine Standorte – zuerst einen anlegen, dann Drucker zuordnen.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </Card>
      <Dialog open={!!editing} onOpenChange={(open) => !open && setEditing(null)}>
        <DialogContent className="sm:max-w-lg">
          {editing && <SiteForm site={editing.site} onDone={() => setEditing(null)} />}
        </DialogContent>
      </Dialog>
    </>
  )
}
