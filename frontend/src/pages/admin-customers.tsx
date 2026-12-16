import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Building, Loader2, MoreHorizontal, Pencil, Plus, Trash2 } from "lucide-react"
import { type FormEvent, useState } from "react"
import { toast } from "sonner"

import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { PageHeader } from "@/components/page-header"
import { assignPolicy, PolicySelect } from "@/components/security/policy-select"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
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
import { api } from "@/lib/api"
import type { Customer } from "@/lib/types"
import { usePolicies } from "@/pages/admin-security"

export function CustomersPage() {
  const customers = useCustomers()
  const policies = usePolicies()
  const client = useQueryClient()
  const [editing, setEditing] = useState<{ customer?: Customer } | null>(null)
  const remove = useMutation({
    mutationFn: (c: Customer) => api.delete<void>(`/customers/${c.id}`),
    onSuccess: () => {
      toast.success("Kunde gelöscht.")
      client.invalidateQueries({ queryKey: ["customers"] })
    },
    onError: (e) => toast.error(e.message),
  })
  const policyName = (id: number | null) => policies.data?.find((p) => p.id === id)?.name

  return (
    <>
      <PageHeader
        title="Kunden"
        description="Mandanten, z. B. Kunden oder Tochterfirmen. Darunter liegen Standorte und Drucker; Benutzer werden Kunden zugeordnet."
        actions={
          <Button onClick={() => setEditing({})}>
            <Plus /> Kunde anlegen
          </Button>
        }
      />
      <Card className="py-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-4">Kunde</TableHead>
              <TableHead className="text-right">Standorte</TableHead>
              <TableHead className="text-right">Drucker</TableHead>
              <TableHead className="text-right">Benutzer</TableHead>
              <TableHead className="hidden md:table-cell">Sicherheitsrichtlinie</TableHead>
              <TableHead className="w-12" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {customers.isPending && (
              <TableRow>
                <TableCell colSpan={6} className="pl-4">
                  <Skeleton className="h-8 w-full" />
                </TableCell>
              </TableRow>
            )}
            {customers.data?.map((c) => (
              <TableRow key={c.id}>
                <TableCell className="pl-4">
                  <div className="flex items-center gap-2">
                    <Building className="size-4 shrink-0 text-muted-foreground" />
                    <div className="min-w-0">
                      <div className="truncate font-medium">{c.name}</div>
                      {c.notes && <div className="truncate text-xs text-muted-foreground">{c.notes}</div>}
                      <div className="truncate text-xs text-muted-foreground">
                        Netze: {c.allowed_networks.length ? c.allowed_networks.join(", ") : "nur über Sammler"}
                      </div>
                    </div>
                  </div>
                </TableCell>
                <TableCell className="text-right tabular-nums">{c.sites}</TableCell>
                <TableCell className="text-right tabular-nums">{c.printers}</TableCell>
                <TableCell className="text-right tabular-nums">{c.users}</TableCell>
                <TableCell className="hidden text-sm md:table-cell">
                  {policyName(c.security_policy_id) ?? <span className="text-muted-foreground">global</span>}
                </TableCell>
                <TableCell className="pr-4 text-right">
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="icon" aria-label="Aktionen">
                        <MoreHorizontal />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem onClick={() => setEditing({ customer: c })}>
                        <Pencil /> Bearbeiten
                      </DropdownMenuItem>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        variant="destructive"
                        onClick={() => {
                          if (window.confirm(`Kunde „${c.name}“ löschen? Eigene Zugangsdaten und Richtlinien werden mitgelöscht.`))
                            remove.mutate(c)
                        }}
                      >
                        <Trash2 /> Löschen
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
      <Dialog open={!!editing} onOpenChange={(open) => !open && setEditing(null)}>
        <DialogContent className="sm:max-w-lg">
          {editing && <CustomerForm customer={editing.customer} onDone={() => setEditing(null)} />}
        </DialogContent>
      </Dialog>
    </>
  )
}

function CustomerForm({ customer, onDone }: { customer?: Customer; onDone: () => void }) {
  const client = useQueryClient()
  const [form, setForm] = useState({ name: customer?.name ?? "", notes: customer?.notes ?? "" })
  const [networks, setNetworks] = useState((customer?.allowed_networks ?? []).join(", "))
  const [require2fa, setRequire2fa] = useState(customer?.require_2fa ?? false)
  const [policyId, setPolicyId] = useState<number | null>(customer?.security_policy_id ?? null)
  const save = useMutation({
    mutationFn: async () => {
      const body = {
        ...form,
        allowed_networks: networks.split(/[\s,;]+/).map((n) => n.trim()).filter(Boolean),
        require_2fa: require2fa,
      }
      const saved = customer
        ? await api.patch<Customer>(`/customers/${customer.id}`, body)
        : await api.post<Customer>("/customers", body)
      await assignPolicy("customer", saved.id, customer?.security_policy_id ?? null, policyId)
      return saved
    },
    onSuccess: (saved) => {
      toast.success(customer ? "Kunde gespeichert." : `Kunde „${saved.name}“ angelegt.`)
      client.invalidateQueries({ queryKey: ["customers"] })
      client.invalidateQueries({ queryKey: ["security"] })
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
        <DialogTitle>{customer ? "Kunde bearbeiten" : "Kunde anlegen"}</DialogTitle>
        <DialogDescription>
          {customer
            ? "Name und Sicherheitsrichtlinie des Kunden."
            : "Danach Standorte anlegen und Benutzer zuordnen. Zugangsdaten lassen sich je Kunde hinterlegen."}
        </DialogDescription>
      </DialogHeader>
      <FormField
        id="c-name"
        label="Name *"
        required
        autoFocus
        placeholder="z. B. Musterfirma GmbH"
        value={form.name}
        onChange={(e) => setForm({ ...form, name: e.target.value })}
      />
      <FormField
        id="c-notes"
        label="Notiz (optional)"
        placeholder="z. B. Ansprechpartner, Kundennummer"
        value={form.notes}
        onChange={(e) => setForm({ ...form, notes: e.target.value })}
      />
      <FormField
        id="c-networks"
        label="Freigegebene Netze (Abfrage über den Server)"
        placeholder="z. B. 10.20.0.0/16, 192.168.50.0/24"
        hint="Nur in diesen Netzen dürfen Administratoren des Kunden Drucker und Netzsuchen über den Server anlegen – damit niemand mit gemeinsamen Zugangsdaten fremde Netze abfragt. Leer = nur über Sammler. Für Oberadmins gilt keine Einschränkung."
        value={networks}
        onChange={(e) => setNetworks(e.target.value)}
      />
      <div className="flex items-start justify-between gap-4 rounded-md border px-3 py-2.5">
        <div className="grid gap-0.5">
          <Label htmlFor="c-2fa">Zwei-Faktor-Anmeldung Pflicht</Label>
          <p className="text-xs text-muted-foreground">
            Für alle Benutzer dieses Kunden (Administratoren und Betrachter). Oberadmins steuern ihre eigene Pflicht unter
            Verwaltung → Benutzer.
          </p>
        </div>
        <Switch id="c-2fa" checked={require2fa} onCheckedChange={setRequire2fa} />
      </div>
      <PolicySelect
        id="c-policy"
        value={policyId}
        onChange={setPolicyId}
        customerId={customer?.id ?? null}
        inheritLabel="globale Richtlinie übernehmen"
      />
      <FormError error={save.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Abbrechen
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />}
          {customer ? "Speichern" : "Anlegen"}
        </Button>
      </DialogFooter>
    </form>
  )
}
