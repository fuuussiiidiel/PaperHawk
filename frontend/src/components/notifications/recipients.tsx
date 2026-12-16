import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Building, Globe, Loader2, MoreHorizontal, Pencil, Printer, Trash2 } from "lucide-react"
import { type FormEvent, useState } from "react"
import { toast } from "sonner"

import { CustomerSelect, useDefaultCustomer } from "@/components/customer-select"
import { FormError } from "@/components/form-error"
import { FormField } from "@/components/form-field"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useMe } from "@/hooks/use-auth"
import { usePrinters } from "@/hooks/use-printers"
import { api } from "@/lib/api"
import { useSelectedCustomer } from "@/lib/customer"
import { isSuperadmin } from "@/lib/roles"
import type { NotificationKinds, Recipient, RecipientScope } from "@/lib/types"
import { cn } from "@/lib/utils"

export function useNotificationKinds() {
  return useQuery({
    queryKey: ["notifications", "kinds"],
    queryFn: () => api.get<NotificationKinds>("/notifications/kinds"),
    staleTime: Infinity,
  })
}

export function useRecipients(printerId?: number) {
  return useQuery({
    queryKey: ["notifications", "recipients", printerId ?? "alle"],
    queryFn: () => api.get<Recipient[]>(`/notifications/recipients${printerId ? `?printer_id=${printerId}` : ""}`),
  })
}

const SCOPE_ICON = { global: Globe, customer: Building, printer: Printer }

export function ScopeLabel({ r }: { r: Recipient }) {
  const Icon = SCOPE_ICON[r.scope]
  const text = r.scope === "global" ? "alle Kunden" : r.scope === "customer" ? r.customer_name : r.printer_name
  return (
    <div className="flex min-w-0 items-start gap-1.5">
      <Icon className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" />
      <div className="min-w-0">
        <div>{text}</div>
        {r.scope === "printer" && r.customer_name && (
          <div className="text-xs text-muted-foreground">{r.customer_name}</div>
        )}
      </div>
    </div>
  )
}

export function RecipientsTable({
  recipients,
  onEdit,
  showScope = true,
}: {
  recipients: Recipient[]
  onEdit: (r: Recipient) => void
  showScope?: boolean
}) {
  const client = useQueryClient()
  const kinds = useNotificationKinds()
  const label = (id: string) => kinds.data?.kinds.find((k) => k.id === id)?.label ?? id
  const remove = useMutation({
    mutationFn: (r: Recipient) => api.delete<void>(`/notifications/recipients/${r.id}`),
    onSuccess: () => {
      toast.success("Empfänger entfernt.")
      client.invalidateQueries({ queryKey: ["notifications"] })
    },
    onError: (e) => toast.error(e.message),
  })
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="pl-4">Empfänger</TableHead>
          {showScope && <TableHead>Gilt für</TableHead>}
          <TableHead>Ereignisse</TableHead>
          <TableHead className="w-12" />
        </TableRow>
      </TableHeader>
      <TableBody>
        {recipients.map((r) => (
          <TableRow key={r.id} className={cn(!r.enabled && "opacity-55")}>
            <TableCell className="pl-4">
              <div className="font-medium">{r.email}</div>
              <div className="text-xs text-muted-foreground">
                {[r.name, r.enabled ? "" : "pausiert"].filter(Boolean).join(" · ") || " "}
              </div>
            </TableCell>
            {showScope && (
              <TableCell className="max-w-64 whitespace-normal">
                <ScopeLabel r={r} />
              </TableCell>
            )}
            <TableCell className="whitespace-normal">
              <div className="flex flex-wrap gap-1">
                {r.events.map((e) => (
                  <Badge key={e} variant="secondary" className="font-normal">
                    {label(e)}
                  </Badge>
                ))}
              </div>
            </TableCell>
            <TableCell className="pr-4 text-right">
              {r.editable && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button variant="ghost" size="icon" aria-label="Aktionen">
                      <MoreHorizontal />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem onClick={() => onEdit(r)}>
                      <Pencil /> Bearbeiten
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem variant="destructive" onClick={() => remove.mutate(r)}>
                      <Trash2 /> Entfernen
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

/** Empfänger anlegen/bearbeiten. Mit `printerId` fest an diesen Drucker gebunden. */
export function RecipientForm({
  recipient,
  printerId,
  onDone,
}: {
  recipient?: Recipient
  printerId?: number
  onDone: () => void
}) {
  const client = useQueryClient()
  const { data: me } = useMe()
  const superadmin = isSuperadmin(me)
  const kinds = useNotificationKinds()
  const printers = usePrinters()
  const selected = useSelectedCustomer()
  const defaultCustomer = useDefaultCustomer(selected)
  const fixedPrinter = printerId !== undefined
  const [scope, setScope] = useState<RecipientScope>(
    recipient?.scope ?? (fixedPrinter ? "printer" : superadmin && selected === null ? "global" : "customer"),
  )
  const [customerId, setCustomerId] = useState<number | null>(recipient?.customer_id ?? defaultCustomer)
  const [printer, setPrinter] = useState<number | null>(recipient?.printer_id ?? printerId ?? null)
  const [email, setEmail] = useState(recipient?.email ?? "")
  const [name, setName] = useState(recipient?.name ?? "")
  const [enabled, setEnabled] = useState(recipient?.enabled ?? true)
  const [events, setEvents] = useState<string[] | null>(recipient?.events ?? null)
  const chosen = events ?? kinds.data?.defaults[scope] ?? []

  const save = useMutation({
    mutationFn: () => {
      const body = { scope, customer_id: customerId, printer_id: printer, email, name, events: chosen, enabled }
      return recipient
        ? api.put<Recipient>(`/notifications/recipients/${recipient.id}`, body)
        : api.post<Recipient>("/notifications/recipients", body)
    },
    onSuccess: () => {
      toast.success(recipient ? "Empfänger gespeichert." : "Empfänger hinzugefügt.")
      client.invalidateQueries({ queryKey: ["notifications"] })
      onDone()
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }

  const scopes: [RecipientScope, string][] = [
    ...(superadmin ? ([["global", "Alle Kunden"]] as [RecipientScope, string][]) : []),
    ["customer", "Kunde"],
    ["printer", "Einzelner Drucker"],
  ]

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{recipient ? "Empfänger bearbeiten" : "Empfänger hinzufügen"}</DialogTitle>
        <DialogDescription>
          Gemeldet wird nur, wenn sich etwas ändert – z. B. wenn ein Toner neu unter die Warnschwelle fällt. Mehrere
          Meldungen kommen gebündelt in einer Mail.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField id="r-email" label="E-Mail *" type="email" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />
        <FormField id="r-name" label="Name (optional)" placeholder="z. B. Frau Becker, Einkauf" value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      {!fixedPrinter && (
        <div className="grid gap-2">
          <Label>Gilt für</Label>
          <div className="inline-flex rounded-md border p-0.5" role="tablist">
            {scopes.map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={scope === key}
                onClick={() => {
                  setScope(key)
                  if (!recipient) setEvents(null)
                }}
                className={cn(
                  "flex-1 rounded px-3 py-1.5 text-sm font-medium transition-colors",
                  scope === key ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent",
                )}
              >
                {label}
              </button>
            ))}
          </div>
          {scope === "global" && (
            <p className="text-xs text-muted-foreground">Meldungen zu allen Druckern aller Kunden – z. B. für Ihr IT-Team.</p>
          )}
        </div>
      )}
      {scope === "customer" && !fixedPrinter && (
        <CustomerSelect id="r-customer" value={customerId} onChange={setCustomerId} />
      )}
      {scope === "printer" && !fixedPrinter && (
        <div className="grid gap-2">
          <Label>Drucker *</Label>
          <Select value={printer ? String(printer) : ""} onValueChange={(v) => setPrinter(Number(v))}>
            <SelectTrigger className="w-full">
              <SelectValue placeholder="Drucker wählen …" />
            </SelectTrigger>
            <SelectContent>
              {(printers.data ?? []).map((p) => (
                <SelectItem key={p.id} value={String(p.id)}>
                  {p.display_name}
                  <span className="text-muted-foreground"> · {[p.customer?.name, p.location].filter(Boolean).join(" · ")}</span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}
      <div className="grid gap-2">
        <Label>Ereignisse</Label>
        <div className="flex flex-wrap gap-1.5">
          {(kinds.data?.kinds ?? []).filter((k) => scope !== "printer" || k.printer).map((k) => {
            const on = chosen.includes(k.id)
            return (
              <button
                key={k.id}
                type="button"
                aria-pressed={on}
                onClick={() => setEvents(on ? chosen.filter((e) => e !== k.id) : [...chosen, k.id])}
                className={cn(
                  "rounded-full border px-3 py-1 text-sm transition-colors",
                  on ? "border-primary bg-primary/15 text-foreground" : "text-muted-foreground hover:bg-accent",
                )}
              >
                {k.label}
              </button>
            )
          })}
        </div>
      </div>
      <div className="flex items-center justify-between rounded-md border px-3 py-2">
        <div>
          <Label htmlFor="r-enabled">Aktiv</Label>
          <p className="text-xs text-muted-foreground">Pausierte Empfänger bekommen vorübergehend nichts.</p>
        </div>
        <Switch id="r-enabled" checked={enabled} onCheckedChange={setEnabled} />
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
